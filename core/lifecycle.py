"""Independent pure-Python calendar date helpers and occupancy for RoadSync (`core/lifecycle.py`)."""
from __future__ import annotations

from datetime import date, timedelta

from .contracts import DateRange, WorkSnapshot


def effective_end(approved_end: date, revised_end: date | None = None) -> date:
    """Return revised_end when set, otherwise approved_end (COALESCE semantics).

    Callers are currently responsible for validating inputs (for example,
    approved_end is not None and revised_end > approved_end); defensive
    validation remains deferred under D-02 and D-25.
    """
    return revised_end if revised_end is not None else approved_end


def ranges_overlap(a_start: date, a_end: date, b_start: date, b_end: date) -> bool:
    """Return True iff inclusive calendar ranges [a_start, a_end] and [b_start, b_end] overlap.

    Callers are currently responsible for validating non-inverted ranges
    (a_start <= a_end and b_start <= b_end); defensive validation remains
    deferred under D-02 and D-25.
    """
    return a_start <= b_end and b_start <= a_end


def compute_end_date(start_date: date, duration_days: int) -> date:
    """Return inclusive calendar end date: start_date + timedelta(days=duration_days - 1).

    Callers are currently responsible for validating duration_days >= 1;
    defensive validation remains deferred under D-02 and D-25.
    """
    return start_date + timedelta(days=duration_days - 1)


def has_short_notice(
    requested_start: date,
    today: date,
    min_notice_days: int = 7,
) -> bool:
    """Return True iff requested_start is earlier than today + min_notice_days.

    Callers are currently responsible for validating min_notice_days >= 0;
    defensive validation remains deferred under D-02 and D-25.
    """
    return requested_start < today + timedelta(days=min_notice_days)


def physical_occupancy(work: WorkSnapshot, *, today: date) -> DateRange | None:
    """Return the active physical occupancy DateRange for a work, or None if terminal."""
    if work.status == "PENDING":
        return DateRange(work.requested_start, work.requested_end)
    if work.status == "APPROVED":
        assert work.approved_start is not None and work.approved_end is not None
        return DateRange(
            work.approved_start,
            effective_end(work.approved_end, work.revised_end),
        )
    if work.status == "ONGOING":
        assert (
            work.approved_end is not None
            and work.actual_start is not None
        )
        end = max(effective_end(work.approved_end, work.revised_end), today)
        return DateRange(work.actual_start, end)
    return None
