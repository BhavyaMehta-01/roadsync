"""Department-side lifecycle services for RoadSync Works."""
from __future__ import annotations

from datetime import date, datetime

from django.db import OperationalError, transaction
from django.db.models import F
from django.utils import timezone

from accounts.permissions import is_department_user
from audit.context import Actor, audited
from core.lifecycle import effective_end, has_short_notice
from roads.models import ConfigVersion, RoadSection, WorkType
from works.models import Work

_LOCK_CONFLICT_SQLSTATES = frozenset({"55P03", "40P01"})


class WorkServiceError(Exception):
    """Structured domain/service error for Works lifecycle operations."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        http_status: int = 400,
        fields: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status
        self.fields = fields or {}


def _is_strict_date(value: object) -> bool:
    """Return True only for calendar date instances (rejecting datetime subclasses)."""
    return isinstance(value, date) and not isinstance(value, datetime)


def _require_strict_bool(value: object, field_name: str) -> bool:
    """Require an explicit bool value rather than coercing arbitrary truthy inputs."""
    if not isinstance(value, bool):
        raise WorkServiceError(
            "VALIDATION_ERROR",
            "Invalid work request inputs.",
            http_status=400,
            fields={field_name: f"{field_name} must be a boolean."},
        )
    return value


def _require_strict_str(value: object, field_name: str) -> str:
    """Require an explicit str value rather than coercing or silently clearing non-strings."""
    if not isinstance(value, str):
        raise WorkServiceError(
            "VALIDATION_ERROR",
            "Invalid work request inputs.",
            http_status=400,
            fields={field_name: f"{field_name} must be a string."},
        )
    return value.strip()


def _require_positive_int(value: object, field_name: str) -> int:
    """Require a positive integer identifier or version."""
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise WorkServiceError(
            "VALIDATION_ERROR",
            "Invalid work request inputs.",
            http_status=400,
            fields={field_name: f"{field_name} must be a positive integer."},
        )
    return value


def _raise_if_lock_conflict(exc: OperationalError) -> None:
    sqlstate = getattr(exc.__cause__, "sqlstate", None)
    if sqlstate in _LOCK_CONFLICT_SQLSTATES:
        raise WorkServiceError(
            "LOCK_CONFLICT",
            "Could not complete operation due to a concurrent lock conflict.",
            http_status=409,
        ) from exc
    raise exc


def _get_today_and_config() -> tuple[date, ConfigVersion]:
    cfg = ConfigVersion.objects.get(pk=1)
    today = cfg.demo_date_override if cfg.demo_date_override is not None else timezone.localdate()
    return today, cfg


def _require_department_actor(actor_user) -> None:
    if not is_department_user(actor_user):
        raise WorkServiceError(
            "PERMISSION_DENIED",
            "Only active department users can perform this operation.",
            http_status=403,
        )


def _get_owned_work_or_404(actor_user, work_id: int) -> Work:
    """Fetch Work scoped to actor_user's department so cross-dept and missing IDs return identical 404s."""
    work = Work.objects.filter(pk=work_id, department_id=actor_user.department_id).first()
    if work is None:
        raise WorkServiceError(
            "NOT_FOUND",
            f"Work {work_id} not found.",
            http_status=404,
        )
    return work


def _validate_work_inputs(
    *,
    section_id: int,
    work_type_id: int,
    requested_start: date,
    requested_end: date,
    closure_level: str,
    description: str,
    emergency_requested: bool,
    emergency_reason: str | None,
    today: date,
    check_start_in_past: bool = True,
) -> tuple[RoadSection, WorkType, str, str | None]:
    fields: dict[str, str] = {}

    clean_desc = (description or "").strip() if isinstance(description, str) else ""
    if not clean_desc:
        fields["description"] = "Description is required."

    if closure_level not in Work.ClosureLevel.values:
        fields["closure_level"] = f"Invalid closure_level: {closure_level!r}."

    if not _is_strict_date(requested_start) or not _is_strict_date(requested_end):
        fields["requested_start"] = "Valid calendar dates (not datetime) are required."
    else:
        if requested_end < requested_start:
            fields["requested_end"] = "requested_end must be on or after requested_start."
        if check_start_in_past and requested_start < today:
            raise WorkServiceError(
                "START_IN_PAST",
                "Requested start date cannot be in the past.",
                http_status=400,
                fields={"requested_start": "Cannot be in the past."},
            )

    clean_emerg_reason: str | None = None
    if emergency_requested:
        clean_emerg_reason = (emergency_reason or "").strip() if isinstance(emergency_reason, str) else ""
        if not clean_emerg_reason:
            fields["emergency_reason"] = "Emergency reason is required when emergency is requested."

    if fields:
        raise WorkServiceError(
            "VALIDATION_ERROR",
            "Invalid work request inputs.",
            http_status=400,
            fields=fields,
        )

    section = RoadSection.objects.filter(pk=section_id).first()
    if section is None:
        raise WorkServiceError(
            "NOT_FOUND",
            f"RoadSection {section_id} not found.",
            http_status=404,
            fields={"section_id": "Road section not found."},
        )

    work_type = WorkType.objects.filter(pk=work_type_id).first()
    if work_type is None:
        raise WorkServiceError(
            "NOT_FOUND",
            f"WorkType {work_type_id} not found.",
            http_status=404,
            fields={"work_type_id": "Work type not found."},
        )

    return section, work_type, clean_desc, clean_emerg_reason


def submit_work(
    *,
    actor_user,
    section_id: int,
    work_type_id: int,
    requested_start: date,
    requested_end: date,
    closure_level: str,
    description: str,
    internal_notes: str = "",
    emergency_requested: bool = False,
    emergency_reason: str | None = None,
    department_id: int | None = None,
) -> Work:
    """Submit a new department Work request (PENDING, or SYSTEM REJECTED on short-notice non-emergency)."""
    _require_department_actor(actor_user)
    if department_id is not None:
        _require_positive_int(department_id, "department_id")
        if department_id != actor_user.department_id:
            raise WorkServiceError(
                "PERMISSION_DENIED",
                "Cannot submit work on behalf of another department.",
                http_status=403,
            )
    _require_positive_int(section_id, "section_id")
    _require_positive_int(work_type_id, "work_type_id")
    emerg_flag = _require_strict_bool(emergency_requested, "emergency_requested")
    clean_notes = _require_strict_str(internal_notes, "internal_notes")

    try:
        with transaction.atomic():
            today, cfg = _get_today_and_config()
            section, work_type, clean_desc, clean_emerg_reason = _validate_work_inputs(
                section_id=section_id,
                work_type_id=work_type_id,
                requested_start=requested_start,
                requested_end=requested_end,
                closure_level=closure_level,
                description=description,
                emergency_requested=emerg_flag,
                emergency_reason=emergency_reason,
                today=today,
                check_start_in_past=True,
            )

            now = timezone.now()
            is_short = has_short_notice(requested_start, today, cfg.min_notice_days)

            with audited(Actor.user(actor_user.pk)):
                if is_short and not emerg_flag:
                    return Work.objects.create(
                        department_id=actor_user.department_id,
                        section=section,
                        work_type=work_type,
                        created_by=actor_user,
                        status=Work.Status.REJECTED,
                        closure_level=closure_level,
                        description=clean_desc,
                        internal_notes=clean_notes,
                        submitted_at=now,
                        short_notice=True,
                        requested_start=requested_start,
                        requested_end=requested_end,
                        rejected_at=now,
                        rejected_by=None,
                        rejection_source=Work.RejectionSource.SYSTEM,
                        rejection_reason_code=Work.RejectionReasonCode.INSUFFICIENT_NOTICE,
                        rejection_reason="Submitted inside the minimum notice period without an emergency request.",
                        version=1,
                    )

                return Work.objects.create(
                    department_id=actor_user.department_id,
                    section=section,
                    work_type=work_type,
                    created_by=actor_user,
                    status=Work.Status.PENDING,
                    closure_level=closure_level,
                    description=clean_desc,
                    internal_notes=clean_notes,
                    submitted_at=now,
                    short_notice=is_short,
                    requested_start=requested_start,
                    requested_end=requested_end,
                    emergency_requested=emerg_flag,
                    emergency_requested_at=now if emerg_flag else None,
                    emergency_reason=clean_emerg_reason,
                    version=1,
                )
    except OperationalError as exc:
        _raise_if_lock_conflict(exc)


def edit_work(
    *,
    actor_user,
    work_id: int,
    expected_version: int,
    section_id: int | None = None,
    work_type_id: int | None = None,
    requested_start: date | None = None,
    requested_end: date | None = None,
    closure_level: str | None = None,
    description: str | None = None,
    internal_notes: str | None = None,
    emergency_requested: bool | None = None,
    emergency_reason: str | None = None,
) -> Work:
    """Edit an eligible PENDING Work request with optimistic concurrency control."""
    _require_department_actor(actor_user)
    _require_positive_int(work_id, "work_id")
    _require_positive_int(expected_version, "expected_version")
    if section_id is not None:
        _require_positive_int(section_id, "section_id")
    if work_type_id is not None:
        _require_positive_int(work_type_id, "work_type_id")
    if internal_notes is not None:
        _require_strict_str(internal_notes, "internal_notes")
    if emergency_requested is not None:
        _require_strict_bool(emergency_requested, "emergency_requested")

    try:
        with transaction.atomic():
            work = _get_owned_work_or_404(actor_user, work_id)

            if work.status != Work.Status.PENDING:
                raise WorkServiceError(
                    "INVALID_STATE",
                    f"Only PENDING work can be edited (current status: {work.status}).",
                    http_status=400,
                )
            if work.version != expected_version:
                raise WorkServiceError(
                    "STALE_VERSION",
                    "Work was modified concurrently; refresh and retry.",
                    http_status=409,
                )

            new_section_id = work.section_id if section_id is None else section_id
            new_work_type_id = work.work_type_id if work_type_id is None else work_type_id
            new_req_start = work.requested_start if requested_start is None else requested_start
            new_req_end = work.requested_end if requested_end is None else requested_end
            new_closure = work.closure_level if closure_level is None else closure_level
            new_desc = work.description if description is None else description
            new_notes = (
                work.internal_notes
                if internal_notes is None
                else _require_strict_str(internal_notes, "internal_notes")
            )

            new_emerg_req = work.emergency_requested if emergency_requested is None else emergency_requested
            new_emerg_reason = work.emergency_reason if emergency_reason is None else emergency_reason

            if work.emergency_confirmed and (
                new_emerg_req != work.emergency_requested
                or (emergency_reason is not None and (emergency_reason or "").strip() != (work.emergency_reason or ""))
            ):
                raise WorkServiceError(
                    "EMERGENCY_CONFIRMED_FROZEN",
                    "Confirmed emergency fields cannot be modified.",
                    http_status=400,
                )

            start_changed = requested_start is not None and requested_start != work.requested_start

            today, cfg = _get_today_and_config()
            section, work_type, clean_desc, clean_emerg_reason = _validate_work_inputs(
                section_id=new_section_id,
                work_type_id=new_work_type_id,
                requested_start=new_req_start,
                requested_end=new_req_end,
                closure_level=new_closure,
                description=new_desc,
                emergency_requested=new_emerg_req,
                emergency_reason=new_emerg_reason,
                today=today,
                check_start_in_past=start_changed,
            )

            # Recompute short_notice and run notice check only when requested_start actually changes;
            # always enforce W9 if short_notice remains True when turning emergency off.
            if start_changed:
                is_short = has_short_notice(new_req_start, today, cfg.min_notice_days)
                if is_short and not new_emerg_req:
                    raise WorkServiceError(
                        "INSUFFICIENT_NOTICE",
                        "Edited start date falls inside the minimum notice period without an emergency request.",
                        http_status=400,
                        fields={"requested_start": "Falls inside minimum notice period."},
                    )
            else:
                is_short = work.short_notice
                if is_short and not new_emerg_req:
                    raise WorkServiceError(
                        "INSUFFICIENT_NOTICE",
                        "Short-notice pending work cannot disable emergency_requested.",
                        http_status=400,
                        fields={"emergency_requested": "Required for short-notice work."},
                    )

            now = timezone.now()
            if not new_emerg_req:
                emerg_at = None
                clean_emerg_reason = None
            elif work.emergency_requested:
                emerg_at = work.emergency_requested_at
            else:
                emerg_at = now

            with audited(Actor.user(actor_user.pk)):
                updated = Work.objects.filter(
                    pk=work_id,
                    version=expected_version,
                    status=Work.Status.PENDING,
                ).update(
                    section=section,
                    work_type=work_type,
                    requested_start=new_req_start,
                    requested_end=new_req_end,
                    closure_level=new_closure,
                    description=clean_desc,
                    internal_notes=new_notes,
                    short_notice=is_short,
                    emergency_requested=new_emerg_req,
                    emergency_requested_at=emerg_at,
                    emergency_reason=clean_emerg_reason,
                    version=F("version") + 1,
                )
            if updated != 1:
                raise WorkServiceError(
                    "STALE_VERSION",
                    "Work was modified concurrently; refresh and retry.",
                    http_status=409,
                )

            # Integration point (Coordination): supersede affected PROPOSED plans for both old and new sections.
            return Work.objects.get(pk=work_id)
    except OperationalError as exc:
        _raise_if_lock_conflict(exc)


def withdraw_work(
    *,
    actor_user,
    work_id: int,
    expected_version: int,
    cancellation_reason: str | None = None,
) -> Work:
    """Withdraw a PENDING Work request (CANCELLED / WITHDRAWN_PENDING)."""
    _require_department_actor(actor_user)
    _require_positive_int(work_id, "work_id")
    _require_positive_int(expected_version, "expected_version")
    clean_reason: str | None = None
    if cancellation_reason is not None:
        clean_reason = _require_strict_str(cancellation_reason, "cancellation_reason") or None

    try:
        with transaction.atomic():
            work = _get_owned_work_or_404(actor_user, work_id)

            if work.status != Work.Status.PENDING:
                raise WorkServiceError(
                    "INVALID_STATE",
                    f"Only PENDING work can be withdrawn (current status: {work.status}).",
                    http_status=400,
                )
            if work.version != expected_version:
                raise WorkServiceError(
                    "STALE_VERSION",
                    "Work was modified concurrently; refresh and retry.",
                    http_status=409,
                )

            now = timezone.now()

            with audited(Actor.user(actor_user.pk)):
                updated = Work.objects.filter(
                    pk=work_id,
                    version=expected_version,
                    status=Work.Status.PENDING,
                ).update(
                    status=Work.Status.CANCELLED,
                    cancellation_kind=Work.CancellationKind.WITHDRAWN_PENDING,
                    cancelled_at=now,
                    cancelled_by=actor_user,
                    cancellation_reason=clean_reason,
                    version=F("version") + 1,
                )
            if updated != 1:
                raise WorkServiceError(
                    "STALE_VERSION",
                    "Work was modified concurrently; refresh and retry.",
                    http_status=409,
                )

            # Integration point (Coordination): supersede affected PROPOSED plans referencing this work.
            return Work.objects.get(pk=work_id)
    except OperationalError as exc:
        _raise_if_lock_conflict(exc)


def start_work(
    *,
    actor_user,
    work_id: int,
    expected_version: int,
    actual_start: date | None = None,
) -> Work:
    """Start an APPROVED Work request (transitions to ONGOING with actual_start defaulting to today)."""
    _require_department_actor(actor_user)
    _require_positive_int(work_id, "work_id")
    _require_positive_int(expected_version, "expected_version")
    if actual_start is not None and not _is_strict_date(actual_start):
        raise WorkServiceError(
            "VALIDATION_ERROR",
            "actual_start must be a valid calendar date (not datetime).",
            http_status=400,
            fields={"actual_start": "Valid calendar date (not datetime) is required."},
        )

    try:
        with transaction.atomic():
            work = _get_owned_work_or_404(actor_user, work_id)

            if work.status != Work.Status.APPROVED:
                raise WorkServiceError(
                    "NOT_APPROVED",
                    f"Only APPROVED work can be started (current status: {work.status}).",
                    http_status=400,
                )
            if work.version != expected_version:
                raise WorkServiceError(
                    "STALE_VERSION",
                    "Work was modified concurrently; refresh and retry.",
                    http_status=409,
                )

            today, _ = _get_today_and_config()
            start_date = today if actual_start is None else actual_start
            planned_end = effective_end(work.approved_end, work.revised_end)

            if start_date < work.approved_start:
                raise WorkServiceError(
                    "START_BEFORE_APPROVED",
                    "Cannot start work before its approved_start date.",
                    http_status=400,
                )
            if start_date > today:
                raise WorkServiceError(
                    "START_IN_FUTURE",
                    "Cannot start work in the future.",
                    http_status=400,
                )
            if start_date > planned_end:
                raise WorkServiceError(
                    "START_AFTER_APPROVED_END",
                    "Cannot start work after its planned end date.",
                    http_status=400,
                )

            with audited(Actor.user(actor_user.pk)):
                updated = Work.objects.filter(
                    pk=work_id,
                    version=expected_version,
                    status=Work.Status.APPROVED,
                ).update(
                    status=Work.Status.ONGOING,
                    actual_start=start_date,
                    version=F("version") + 1,
                )
            if updated != 1:
                raise WorkServiceError(
                    "STALE_VERSION",
                    "Work was modified concurrently; refresh and retry.",
                    http_status=409,
                )

            return Work.objects.get(pk=work_id)
    except OperationalError as exc:
        _raise_if_lock_conflict(exc)


def complete_work(
    *,
    actor_user,
    work_id: int,
    expected_version: int,
    actual_end: date | None = None,
    closure_level: str | None = None,
) -> Work:
    """Complete an ONGOING Work request, bumping work.version and section.occupancy_version.

    NOTE (F2 — BLOCKED ON HETAV'S LOCKING HELPER & PROTECTION PR #14):
    This implementation is NOT final/contract-compliant until Hetav's `locking.py`
    (`ConfigVersion` FOR SHARE + ascending `RoadSection` FOR UPDATE) and Hetvi's
    `resurfacing.on_work_completed(work)` hook are merged and integrated here.

    NOTE (N4 — PROVISIONAL CLOSURE_LEVEL BEHAVIOUR):
    The baseline does not explicitly define whether closure_level may be changed
    when completing a Work. The service currently accepts an optional validated
    closure_level (NONE, PARTIAL or FULL), otherwise retaining the stored value.
    This behaviour is provisional and awaits project-lead confirmation.
    """
    _require_department_actor(actor_user)
    _require_positive_int(work_id, "work_id")
    _require_positive_int(expected_version, "expected_version")
    if actual_end is not None and not _is_strict_date(actual_end):
        raise WorkServiceError(
            "VALIDATION_ERROR",
            "actual_end must be a valid calendar date (not datetime).",
            http_status=400,
            fields={"actual_end": "Valid calendar date (not datetime) is required."},
        )

    try:
        with transaction.atomic():
            work = _get_owned_work_or_404(actor_user, work_id)

            if work.status != Work.Status.ONGOING:
                raise WorkServiceError(
                    "NOT_ONGOING",
                    f"Only ONGOING work can be completed (current status: {work.status}).",
                    http_status=400,
                )
            if work.version != expected_version:
                raise WorkServiceError(
                    "STALE_VERSION",
                    "Work was modified concurrently; refresh and retry.",
                    http_status=409,
                )

            # Integration point (Locking — F2): acquire ConfigVersion FOR SHARE +
            # lock_sections([work.section_id]) at transaction start once locking.py is merged.
            today, _ = _get_today_and_config()
            end_date = today if actual_end is None else actual_end
            new_closure = work.closure_level if closure_level is None else closure_level

            if new_closure not in Work.ClosureLevel.values:
                raise WorkServiceError(
                    "VALIDATION_ERROR",
                    f"Invalid closure_level: {new_closure!r}.",
                    http_status=400,
                    fields={"closure_level": f"Invalid closure_level: {new_closure!r}."},
                )
            if end_date < work.actual_start:
                raise WorkServiceError(
                    "END_BEFORE_START",
                    "actual_end cannot be before actual_start.",
                    http_status=400,
                    fields={"actual_end": "Cannot be before actual_start."},
                )
            if end_date > today:
                raise WorkServiceError(
                    "END_IN_FUTURE",
                    "actual_end cannot be in the future.",
                    http_status=400,
                    fields={"actual_end": "Cannot be in the future."},
                )

            with audited(Actor.user(actor_user.pk)):
                updated = Work.objects.filter(
                    pk=work_id,
                    version=expected_version,
                    status=Work.Status.ONGOING,
                ).update(
                    status=Work.Status.COMPLETED,
                    actual_end=end_date,
                    closure_level=new_closure,
                    version=F("version") + 1,
                )
                if updated != 1:
                    raise WorkServiceError(
                        "STALE_VERSION",
                        "Work was modified concurrently; refresh and retry.",
                        http_status=409,
                    )

                # Integration point (Locking — F2): delegate to locking.bump_section_version(work.section_id).
                RoadSection.objects.filter(pk=work.section_id).update(
                    occupancy_version=F("occupancy_version") + 1
                )

                # Integration point (Protection PR #14 — F3): call resurfacing.on_work_completed(work)
                # inside this completion transaction to update last_resurfaced_date when resurfaces=True.

            return Work.objects.get(pk=work_id)
    except OperationalError as exc:
        _raise_if_lock_conflict(exc)
