"""Shared pure-Python domain and result contracts for RoadSync (`core/contracts.py`).

Framework-independent frozen dataclasses using Python standard library only.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal, get_args

WorkStatus = Literal[
    "PENDING",
    "APPROVED",
    "ONGOING",
    "COMPLETED",
    "REJECTED",
    "CANCELLED",
]
ClosureLevel = Literal["NONE", "PARTIAL", "FULL"]
CancellationKind = Literal["WITHDRAWN_PENDING", "CANCELLED_APPROVED"]
ValidationOutcome = Literal["ACCEPTED", "STORED_REJECTED", "INVALID_NO_RECORD"]
ValidationReasonCode = Literal[
    "START_IN_PAST",
    "INSUFFICIENT_NOTICE",
    "NOT_AN_EXTENSION",
    "START_BEFORE_APPROVED",
    "START_IN_FUTURE",
    "START_AFTER_APPROVED_END",
    "NOT_APPROVED",
    "END_BEFORE_START",
    "END_IN_FUTURE",
    "NOT_ONGOING",
    "INVALID_DURATION",
    "EMERGENCY_REASON_REQUIRED",
    "INVALID_EXTENSION_STATUS",
]
ClashNeedCode = Literal["DATE_CLASH_PENDING", "DATE_CLASH_APPROVED"]
ProtectionDirection = Literal[
    "EXCAVATION_ON_RESURFACED",
    "RESURFACING_ON_EXCAVATION",
]
ProtectionSeverity = Literal["HARD", "SOFT_WARNING"]

_WORK_STATUSES = frozenset(get_args(WorkStatus))
_CLOSURE_LEVELS = frozenset(get_args(ClosureLevel))
_CANCELLATION_KINDS = frozenset(get_args(CancellationKind))
_VALIDATION_OUTCOMES = frozenset(get_args(ValidationOutcome))
_VALIDATION_REASON_CODES = frozenset(get_args(ValidationReasonCode))
_CLASH_NEED_CODES = frozenset(get_args(ClashNeedCode))
_PROTECTION_DIRECTIONS = frozenset(get_args(ProtectionDirection))
_PROTECTION_SEVERITIES = frozenset(get_args(ProtectionSeverity))
_PROTECTION_OTHER_STATUSES = frozenset({"PENDING", "APPROVED", "ONGOING"})


def _require_positive_int(value: int, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{field_name} must be a positive integer, got {value!r}")
    return value


def _require_non_negative_int(value: int, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{field_name} must be a non-negative integer, got {value!r}")
    return value


def _require_non_blank_str(value: str, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-blank string")
    return value


def _require_aware_datetime(value: datetime, field_name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must be a timezone-aware datetime")
    return value


def _require_date(value: date, field_name: str) -> date:
    if not isinstance(value, date) or isinstance(value, datetime):
        raise ValueError(f"{field_name} must be a calendar date (not datetime), got {value!r}")
    return value


def _require_choice(value: object, allowed: frozenset[str], field_name: str) -> None:
    # Check the type first: set membership hashes the value, so an unhashable
    # value (for example a list) would otherwise raise TypeError, not ValueError.
    if not isinstance(value, str) or value not in allowed:
        raise ValueError(f"Unsupported {field_name}: {value!r}")


@dataclass(frozen=True)
class WorkTypeInfo:
    """Pure-Python projection of work-type flags."""

    work_type_id: int
    code: str
    resurfaces: bool
    excavates: bool

    def __post_init__(self) -> None:
        _require_positive_int(self.work_type_id, "work_type_id")
        _require_non_blank_str(self.code, "code")
        if not isinstance(self.resurfaces, bool):
            raise ValueError("resurfaces must be a bool")
        if not isinstance(self.excavates, bool):
            raise ValueError("excavates must be a bool")


@dataclass(frozen=True)
class DateRange:
    """Inclusive calendar date interval [start_date, end_date]."""

    start_date: date
    end_date: date

    def __post_init__(self) -> None:
        _require_date(self.start_date, "start_date")
        _require_date(self.end_date, "end_date")
        if self.start_date > self.end_date:
            raise ValueError(
                f"start_date ({self.start_date}) must be <= end_date ({self.end_date})"
            )


@dataclass(frozen=True)
class WorkSnapshot:
    """Immutable snapshot of a work request across its lifecycle."""

    work_id: int | None
    section_id: int
    department_id: int
    work_type: WorkTypeInfo
    status: WorkStatus
    closure_level: ClosureLevel
    requested_start: date
    requested_end: date
    submitted_at: datetime | None = None
    approved_start: date | None = None
    approved_end: date | None = None
    revised_end: date | None = None
    actual_start: date | None = None
    actual_end: date | None = None
    cancellation_kind: CancellationKind | None = None
    emergency_requested: bool = False
    emergency_reason: str | None = None
    emergency_confirmed: bool = False

    def __post_init__(self) -> None:
        if self.work_id is not None:
            _require_positive_int(self.work_id, "work_id")
        _require_positive_int(self.section_id, "section_id")
        _require_positive_int(self.department_id, "department_id")
        if not isinstance(self.work_type, WorkTypeInfo):
            raise ValueError("work_type must be a WorkTypeInfo instance")
        _require_choice(self.status, _WORK_STATUSES, "status")
        _require_choice(self.closure_level, _CLOSURE_LEVELS, "closure_level")
        if self.submitted_at is not None:
            _require_aware_datetime(self.submitted_at, "submitted_at")
        _require_date(self.requested_start, "requested_start")
        _require_date(self.requested_end, "requested_end")
        for date_field, date_val in (
            ("approved_start", self.approved_start),
            ("approved_end", self.approved_end),
            ("revised_end", self.revised_end),
            ("actual_start", self.actual_start),
            ("actual_end", self.actual_end),
        ):
            if date_val is not None:
                _require_date(date_val, date_field)
        if self.requested_start > self.requested_end:
            raise ValueError("requested_start must be <= requested_end")

        if self.revised_end is not None:
            if self.approved_end is None or self.revised_end <= self.approved_end:
                raise ValueError("revised_end requires approved_end and revised_end > approved_end")

        self._validate_status_fields()
        self._validate_emergency_fields()

    def _validate_status_fields(self) -> None:
        if self.status in ("PENDING", "REJECTED"):
            if any(
                v is not None
                for v in (
                    self.approved_start,
                    self.approved_end,
                    self.revised_end,
                    self.actual_start,
                    self.actual_end,
                    self.cancellation_kind,
                )
            ):
                raise ValueError(
                    f"{self.status} work must not have approved, actual, or cancellation_kind fields"
                )
            return

        if self.status == "APPROVED":
            if self.approved_start is None or self.approved_end is None:
                raise ValueError("APPROVED work requires approved_start and approved_end")
            if self.approved_start > self.approved_end:
                raise ValueError("approved_start must be <= approved_end")
            if any(
                v is not None
                for v in (self.actual_start, self.actual_end, self.cancellation_kind)
            ):
                raise ValueError("APPROVED work must not have actual dates or cancellation_kind")
            return

        if self.status == "ONGOING":
            if (
                self.approved_start is None
                or self.approved_end is None
                or self.actual_start is None
            ):
                raise ValueError("ONGOING work requires approved_start, approved_end, and actual_start")
            if self.approved_start > self.approved_end:
                raise ValueError("approved_start must be <= approved_end")
            eff_end = self.revised_end if self.revised_end is not None else self.approved_end
            if not (self.approved_start <= self.actual_start <= eff_end):
                raise ValueError("ONGOING actual_start must lie within [approved_start, effective_end]")
            if self.actual_end is not None or self.cancellation_kind is not None:
                raise ValueError("ONGOING work must not have actual_end or cancellation_kind")
            return

        if self.status == "COMPLETED":
            if (
                self.approved_start is None
                or self.approved_end is None
                or self.actual_start is None
                or self.actual_end is None
            ):
                raise ValueError(
                    "COMPLETED work requires approved_start, approved_end, actual_start, and actual_end"
                )
            if self.approved_start > self.approved_end:
                raise ValueError("approved_start must be <= approved_end")
            eff_end = self.revised_end if self.revised_end is not None else self.approved_end
            if not (self.approved_start <= self.actual_start <= eff_end):
                raise ValueError("COMPLETED actual_start must lie within [approved_start, effective_end]")
            if self.actual_start > self.actual_end:
                raise ValueError("actual_start must be <= actual_end")
            if self.cancellation_kind is not None:
                raise ValueError("COMPLETED work must not have cancellation_kind")
            return

        # CANCELLED
        if self.actual_start is not None or self.actual_end is not None:
            raise ValueError("CANCELLED work must not have actual_start or actual_end")
        if self.cancellation_kind is not None:
            _require_choice(self.cancellation_kind, _CANCELLATION_KINDS, "cancellation_kind")
        if self.cancellation_kind == "WITHDRAWN_PENDING":
            if any(v is not None for v in (self.approved_start, self.approved_end, self.revised_end)):
                raise ValueError("WITHDRAWN_PENDING work must not have approved dates")
        elif self.cancellation_kind == "CANCELLED_APPROVED":
            if self.approved_start is None or self.approved_end is None:
                raise ValueError("CANCELLED_APPROVED work requires approved_start and approved_end")
            if self.approved_start > self.approved_end:
                raise ValueError("approved_start must be <= approved_end")
        elif (self.approved_start is None) != (self.approved_end is None):
            raise ValueError("CANCELLED work approved_start and approved_end must both be set or both None")
        elif self.approved_start is not None and self.approved_end is not None:
            if self.approved_start > self.approved_end:
                raise ValueError("approved_start must be <= approved_end")

    def _validate_emergency_fields(self) -> None:
        if not isinstance(self.emergency_requested, bool):
            raise ValueError("emergency_requested must be a bool")
        if not isinstance(self.emergency_confirmed, bool):
            raise ValueError("emergency_confirmed must be a bool")
        if self.emergency_confirmed and not self.emergency_requested:
            raise ValueError("emergency_confirmed requires emergency_requested=True")
        if self.emergency_requested:
            if not isinstance(self.emergency_reason, str) or not self.emergency_reason.strip():
                raise ValueError("emergency_requested requires a non-blank emergency_reason")


@dataclass(frozen=True)
class SectionHistory:
    """Resurfacing history for a single atomic road section."""

    section_id: int
    last_resurfaced_date: date | None = None

    def __post_init__(self) -> None:
        _require_positive_int(self.section_id, "section_id")
        if self.last_resurfaced_date is not None:
            _require_date(self.last_resurfaced_date, "last_resurfaced_date")


@dataclass(frozen=True)
class PolicyConfig:
    """Admin-configurable policy thresholds (matching baseline defaults)."""

    min_notice_days: int = 7
    resurfacing_protection_years: int = 2
    plan_response_deadline_days: int = 3

    def __post_init__(self) -> None:
        _require_non_negative_int(self.min_notice_days, "min_notice_days")
        _require_non_negative_int(
            self.resurfacing_protection_years, "resurfacing_protection_years"
        )
        _require_non_negative_int(
            self.plan_response_deadline_days, "plan_response_deadline_days"
        )


@dataclass(frozen=True)
class ValidationResult:
    """Structured outcome returned by lifecycle validation helpers."""

    outcome: ValidationOutcome
    reason_code: ValidationReasonCode | None = None
    message: str = ""
    computed_end: date | None = None
    short_notice: bool = False

    def __post_init__(self) -> None:
        _require_choice(self.outcome, _VALIDATION_OUTCOMES, "outcome")
        if self.reason_code is not None:
            _require_choice(self.reason_code, _VALIDATION_REASON_CODES, "reason_code")
        if not isinstance(self.message, str):
            raise ValueError(f"message must be a string, got {self.message!r}")
        if not isinstance(self.short_notice, bool):
            raise ValueError("short_notice must be a bool")
        if self.computed_end is not None:
            _require_date(self.computed_end, "computed_end")

        if self.outcome == "ACCEPTED":
            if self.reason_code is not None:
                raise ValueError("ACCEPTED outcome must have reason_code=None")
        elif self.outcome == "STORED_REJECTED":
            if self.reason_code != "INSUFFICIENT_NOTICE":
                raise ValueError("STORED_REJECTED requires reason_code='INSUFFICIENT_NOTICE'")
            if not self.short_notice:
                raise ValueError("STORED_REJECTED requires short_notice=True")
            if self.computed_end is None:
                raise ValueError("STORED_REJECTED requires computed_end")
        elif self.outcome == "INVALID_NO_RECORD":
            if self.reason_code is None:
                raise ValueError("INVALID_NO_RECORD requires a non-None reason_code")
            if self.computed_end is not None:
                raise ValueError("INVALID_NO_RECORD must have computed_end=None")
            if self.short_notice:
                raise ValueError("INVALID_NO_RECORD must have short_notice=False")


@dataclass(frozen=True)
class ConflictItem:
    """Symmetric date-overlap conflict detected between two persisted works."""

    section_id: int
    work_a_id: int
    work_b_id: int
    work_a_status: WorkStatus
    work_b_status: WorkStatus
    overlap_range: DateRange
    need_code: ClashNeedCode

    def __post_init__(self) -> None:
        _require_positive_int(self.section_id, "section_id")
        _require_positive_int(self.work_a_id, "work_a_id")
        _require_positive_int(self.work_b_id, "work_b_id")
        if self.work_a_id >= self.work_b_id:
            raise ValueError(
                f"work_a_id ({self.work_a_id}) must be < work_b_id ({self.work_b_id})"
            )
        _require_choice(self.work_a_status, _WORK_STATUSES, "work_a_status")
        _require_choice(self.work_b_status, _WORK_STATUSES, "work_b_status")
        if not isinstance(self.overlap_range, DateRange):
            raise ValueError("overlap_range must be a DateRange instance")
        _require_choice(self.need_code, _CLASH_NEED_CODES, "need_code")


@dataclass(frozen=True, kw_only=True)
class ProtectionFinding:
    """Single resurfacing/excavation protection finding on an atomic section."""

    direction: ProtectionDirection
    severity: ProtectionSeverity
    other_work_id: int | None
    other_status: WorkStatus | None
    anchor_date: date
    protected_range: DateRange
    overlap_range: DateRange
    message: str = ""

    @property
    def is_blocking(self) -> bool:
        return self.severity == "HARD"

    def __post_init__(self) -> None:
        _require_choice(self.direction, _PROTECTION_DIRECTIONS, "direction")
        _require_choice(self.severity, _PROTECTION_SEVERITIES, "severity")

        if (self.other_work_id is None) != (self.other_status is None):
            raise ValueError(
                "other_work_id and other_status must either both be None or both be present"
            )
        if self.other_work_id is not None:
            _require_positive_int(self.other_work_id, "other_work_id")
            _require_choice(self.other_status, _PROTECTION_OTHER_STATUSES, "other_status")
        else:
            if self.direction != "EXCAVATION_ON_RESURFACED" or self.severity != "HARD":
                raise ValueError(
                    "History finding (other_work_id=None) is valid only for "
                    "EXCAVATION_ON_RESURFACED with HARD severity"
                )

        _require_date(self.anchor_date, "anchor_date")
        if not isinstance(self.protected_range, DateRange):
            raise ValueError("protected_range must be a DateRange instance")
        if not isinstance(self.overlap_range, DateRange):
            raise ValueError("overlap_range must be a DateRange instance")
        if self.protected_range.start_date != self.anchor_date:
            raise ValueError(
                f"protected_range.start_date ({self.protected_range.start_date}) "
                f"must equal anchor_date ({self.anchor_date})"
            )
        if (
            self.overlap_range.start_date < self.protected_range.start_date
            or self.overlap_range.end_date > self.protected_range.end_date
        ):
            raise ValueError(
                "overlap_range must be contained within protected_range"
            )
        if not isinstance(self.message, str):
            raise ValueError("message must be a string")


@dataclass(frozen=True)
class ProtectionResult:
    """Aggregated resurfacing protection evaluation result for a section."""

    protection_years: int
    findings: tuple[ProtectionFinding, ...] = ()

    @property
    def is_blocked(self) -> bool:
        return any(finding.is_blocking for finding in self.findings)

    @property
    def has_warnings(self) -> bool:
        return any(finding.severity == "SOFT_WARNING" for finding in self.findings)

    def __post_init__(self) -> None:
        _require_non_negative_int(self.protection_years, "protection_years")
        if not isinstance(self.findings, tuple):
            raise ValueError("findings must be a tuple of ProtectionFinding instances")
        for finding in self.findings:
            if not isinstance(finding, ProtectionFinding):
                raise ValueError("findings must contain only ProtectionFinding instances")
        if self.protection_years == 0 and self.findings:
            raise ValueError("findings must be empty when protection_years == 0")

        keys = [(finding.direction, finding.other_work_id) for finding in self.findings]
        if len(set(keys)) != len(keys):
            raise ValueError("findings must be unique per (direction, other_work_id)")

        expected_order = tuple(
            sorted(
                self.findings,
                key=lambda f: (
                    f.direction,
                    f.other_work_id is not None,
                    f.other_work_id or 0,
                ),
            )
        )
        if self.findings != expected_order:
            raise ValueError(
                "findings must be sorted deterministically by (direction, history first, other_work_id)"
            )
