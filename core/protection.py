"""Pure-Python resurfacing and excavation protection checks."""
from __future__ import annotations

from datetime import date

from .contracts import (
    DateRange,
    PolicyConfig,
    ProtectionFinding,
    ProtectionResult,
    SectionHistory,
    WorkSnapshot,
)
from .lifecycle import physical_occupancy, ranges_overlap


def _protection_end(anchor: date, years: int) -> date:
    """Return the calendar anniversary, clamping a non-leap Feb 29 to Feb 28."""
    target_year = anchor.year + years
    try:
        return anchor.replace(year=target_year)
    except ValueError:
        if anchor.month == 2 and anchor.day == 29:
            return date(target_year, 2, 28)
        raise


def _overlap(left: DateRange, right: DateRange) -> DateRange | None:
    if not ranges_overlap(
        left.start_date, left.end_date, right.start_date, right.end_date
    ):
        return None
    return DateRange(
        start_date=max(left.start_date, right.start_date),
        end_date=min(left.end_date, right.end_date),
    )


def check_protection(
    candidate: WorkSnapshot,
    *,
    works: tuple[WorkSnapshot, ...],
    section_history: SectionHistory | None,
    policy: PolicyConfig,
) -> ProtectionResult:
    """Check a candidate against resurfacing history and existing excavation.

    ``works`` contains persisted existing work snapshots; the candidate is
    separate. Physical occupancy is interpreted by the shared lifecycle helper
    using the current calendar date for its overdue-ONGOING rule.
    """
    if not isinstance(candidate, WorkSnapshot):
        raise ValueError("candidate must be a WorkSnapshot instance")
    if not isinstance(works, tuple):
        raise ValueError("works must be a tuple of WorkSnapshot instances")
    if section_history is not None and not isinstance(section_history, SectionHistory):
        raise ValueError("section_history must be a SectionHistory instance or None")
    if not isinstance(policy, PolicyConfig):
        raise ValueError("policy must be a PolicyConfig instance")
    if (
        section_history is not None
        and section_history.section_id != candidate.section_id
    ):
        raise ValueError(
            "section_history.section_id must match candidate.section_id"
        )

    seen_ids: set[int] = set()
    for work in works:
        if not isinstance(work, WorkSnapshot):
            raise ValueError("works must contain only WorkSnapshot instances")
        if work.work_id is None:
            raise ValueError("existing work must have a persisted work_id")
        if work.work_id in seen_ids:
            raise ValueError(f"Duplicate work_id in works: {work.work_id}")
        seen_ids.add(work.work_id)

    years = policy.resurfacing_protection_years
    if years == 0:
        return ProtectionResult(protection_years=0)

    today = date.today()
    findings: list[ProtectionFinding] = []
    candidate_range = physical_occupancy(candidate, today=today)

    # Completed resurfacing is represented by SectionHistory, never by an
    # active completed WorkSnapshot.
    if (
        candidate.work_type.excavates
        and candidate_range is not None
        and section_history is not None
        and section_history.last_resurfaced_date is not None
    ):
        anchor = section_history.last_resurfaced_date
        protected = DateRange(anchor, _protection_end(anchor, years))
        overlap = _overlap(candidate_range, protected)
        if overlap is not None:
            findings.append(
                ProtectionFinding(
                    direction="EXCAVATION_ON_RESURFACED",
                    severity="HARD",
                    other_work_id=None,
                    other_status=None,
                    anchor_date=anchor,
                    protected_range=protected,
                    overlap_range=overlap,
                )
            )

    if candidate.work_type.resurfaces and candidate_range is not None:
        for work in works:
            # The API says works excludes candidate; guard against accidental
            # self inclusion as well so the candidate can never conflict with itself.
            if work.work_id == candidate.work_id:
                continue
            if work.section_id != candidate.section_id:
                continue
            if not work.work_type.excavates:
                continue

            excavation_range = physical_occupancy(work, today=today)
            if excavation_range is None:
                continue
            anchor = excavation_range.end_date
            protected = DateRange(anchor, _protection_end(anchor, years))
            overlap = _overlap(candidate_range, protected)
            if overlap is None:
                continue
            severity = "SOFT_WARNING" if work.status == "PENDING" else "HARD"
            findings.append(
                ProtectionFinding(
                    direction="RESURFACING_ON_EXCAVATION",
                    severity=severity,
                    other_work_id=work.work_id,
                    other_status=work.status,
                    anchor_date=anchor,
                    protected_range=protected,
                    overlap_range=overlap,
                )
            )

    # ProtectionResult validates this canonical ordering and uniqueness.
    findings.sort(
        key=lambda finding: (
            finding.direction,
            finding.other_work_id is not None,
            finding.other_work_id or 0,
        )
    )
    return ProtectionResult(protection_years=years, findings=tuple(findings))
