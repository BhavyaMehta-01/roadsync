"""Unit tests for independent date helpers in `core/lifecycle.py`."""
from datetime import date
import unittest

from core.contracts import DateRange, WorkSnapshot, WorkTypeInfo
from core.lifecycle import (
    compute_end_date,
    effective_end,
    has_short_notice,
    physical_occupancy,
    ranges_overlap,
)


class LifecycleDateHelpersTests(unittest.TestCase):
    def test_effective_end_with_and_without_revised_end(self) -> None:
        approved = date(2026, 5, 10)
        revised = date(2026, 5, 15)
        self.assertEqual(effective_end(approved, None), approved)
        self.assertEqual(effective_end(approved), approved)
        self.assertEqual(effective_end(approved, revised), revised)

    def test_ranges_overlap_inclusive_and_symmetric(self) -> None:
        # Partial overlap
        self.assertTrue(
            ranges_overlap(
                date(2026, 6, 1), date(2026, 6, 5), date(2026, 6, 3), date(2026, 6, 8)
            )
        )
        self.assertTrue(
            ranges_overlap(
                date(2026, 6, 3), date(2026, 6, 8), date(2026, 6, 1), date(2026, 6, 5)
            )
        )

        # Equal single-day and multi-day ranges
        self.assertTrue(
            ranges_overlap(
                date(2026, 6, 1), date(2026, 6, 1), date(2026, 6, 1), date(2026, 6, 1)
            )
        )
        self.assertTrue(
            ranges_overlap(
                date(2026, 6, 1), date(2026, 6, 5), date(2026, 6, 1), date(2026, 6, 5)
            )
        )

        # Boundary-touching ranges (end == other start) must overlap
        self.assertTrue(
            ranges_overlap(
                date(2026, 6, 1), date(2026, 6, 5), date(2026, 6, 5), date(2026, 6, 9)
            )
        )
        self.assertTrue(
            ranges_overlap(
                date(2026, 6, 5), date(2026, 6, 9), date(2026, 6, 1), date(2026, 6, 5)
            )
        )

        # Contiguous non-overlapping ranges (end + 1 day == other start)
        self.assertFalse(
            ranges_overlap(
                date(2026, 6, 1), date(2026, 6, 5), date(2026, 6, 6), date(2026, 6, 9)
            )
        )
        self.assertFalse(
            ranges_overlap(
                date(2026, 6, 6), date(2026, 6, 9), date(2026, 6, 1), date(2026, 6, 5)
            )
        )

        # Complete containment (outer range encloses inner range, both directions)
        self.assertTrue(
            ranges_overlap(
                date(2026, 6, 1), date(2026, 6, 10), date(2026, 6, 3), date(2026, 6, 5)
            )
        )
        self.assertTrue(
            ranges_overlap(
                date(2026, 6, 3), date(2026, 6, 5), date(2026, 6, 1), date(2026, 6, 10)
            )
        )

    def test_compute_end_date_inclusive_and_calendar_boundaries(self) -> None:
        # Duration 1 returns the same start date
        self.assertEqual(compute_end_date(date(2026, 4, 10), 1), date(2026, 4, 10))
        # Multi-day across month boundary
        self.assertEqual(compute_end_date(date(2026, 4, 29), 4), date(2026, 5, 2))
        # Leap-year February boundary
        self.assertEqual(compute_end_date(date(2024, 2, 28), 3), date(2024, 3, 1))
        # Year boundary
        self.assertEqual(compute_end_date(date(2026, 12, 30), 5), date(2027, 1, 3))

    def test_has_short_notice_thresholds_and_explicit_today(self) -> None:
        today = date(2026, 7, 10)
        # N + 6 -> short notice
        self.assertTrue(has_short_notice(date(2026, 7, 16), today))
        # N + 7 -> valid (not short notice)
        self.assertFalse(has_short_notice(date(2026, 7, 17), today))
        # N + 8 -> valid
        self.assertFalse(has_short_notice(date(2026, 7, 18), today))
        # Past date relative to explicit today
        self.assertTrue(has_short_notice(date(2026, 7, 9), today))
        # Custom min_notice_days = 0
        self.assertFalse(has_short_notice(today, today, min_notice_days=0))
        self.assertTrue(has_short_notice(date(2026, 7, 9), today, min_notice_days=0))
        # Custom non-zero min_notice_days = 3 (N + 2 short notice, N + 3 valid)
        self.assertTrue(has_short_notice(date(2026, 7, 12), today, min_notice_days=3))
        self.assertFalse(has_short_notice(date(2026, 7, 13), today, min_notice_days=3))

    def test_physical_occupancy_by_status(self) -> None:
        wt = WorkTypeInfo(work_type_id=1, code="EXCAVATION", resurfaces=False, excavates=True)
        today = date(2026, 8, 10)

        pending = WorkSnapshot(
            work_id=1,
            section_id=1,
            department_id=1,
            work_type=wt,
            status="PENDING",
            closure_level="NONE",
            requested_start=date(2026, 8, 20),
            requested_end=date(2026, 8, 25),
        )
        self.assertEqual(
            physical_occupancy(pending, today=today),
            DateRange(date(2026, 8, 20), date(2026, 8, 25)),
        )

        approved = WorkSnapshot(
            work_id=2,
            section_id=1,
            department_id=1,
            work_type=wt,
            status="APPROVED",
            closure_level="PARTIAL",
            requested_start=date(2026, 8, 12),
            requested_end=date(2026, 8, 15),
            approved_start=date(2026, 8, 12),
            approved_end=date(2026, 8, 15),
            revised_end=date(2026, 8, 18),
        )
        self.assertEqual(
            physical_occupancy(approved, today=today),
            DateRange(date(2026, 8, 12), date(2026, 8, 18)),
        )

        approved_no_revision = WorkSnapshot(
            work_id=20,
            section_id=1,
            department_id=1,
            work_type=wt,
            status="APPROVED",
            closure_level="NONE",
            requested_start=date(2026, 8, 12),
            requested_end=date(2026, 8, 15),
            approved_start=date(2026, 8, 12),
            approved_end=date(2026, 8, 15),
        )
        self.assertEqual(
            physical_occupancy(approved_no_revision, today=today),
            DateRange(date(2026, 8, 12), date(2026, 8, 15)),
        )

        # ONGOING with revised_end extending past today: uses revised_end
        ongoing_extended = WorkSnapshot(
            work_id=21,
            section_id=1,
            department_id=1,
            work_type=wt,
            status="ONGOING",
            closure_level="FULL",
            requested_start=date(2026, 8, 5),
            requested_end=date(2026, 8, 12),
            approved_start=date(2026, 8, 5),
            approved_end=date(2026, 8, 12),
            revised_end=date(2026, 8, 16),
            actual_start=date(2026, 8, 6),
        )
        self.assertEqual(
            physical_occupancy(ongoing_extended, today=today),
            DateRange(date(2026, 8, 6), date(2026, 8, 16)),
        )

        # ONGOING single-day boundary where actual_start == approved_end == today
        ongoing_same_day = WorkSnapshot(
            work_id=22,
            section_id=1,
            department_id=1,
            work_type=wt,
            status="ONGOING",
            closure_level="NONE",
            requested_start=today,
            requested_end=today,
            approved_start=today,
            approved_end=today,
            actual_start=today,
        )
        self.assertEqual(
            physical_occupancy(ongoing_same_day, today=today),
            DateRange(today, today),
        )

        # ONGOING within approved window: starts at actual_start, ends at effective_end
        ongoing_on_time = WorkSnapshot(
            work_id=3,
            section_id=1,
            department_id=1,
            work_type=wt,
            status="ONGOING",
            closure_level="FULL",
            requested_start=date(2026, 8, 5),
            requested_end=date(2026, 8, 15),
            approved_start=date(2026, 8, 5),
            approved_end=date(2026, 8, 15),
            actual_start=date(2026, 8, 7),
        )
        self.assertEqual(
            physical_occupancy(ongoing_on_time, today=today),
            DateRange(date(2026, 8, 7), date(2026, 8, 15)),
        )

        # Overdue ONGOING: extends to today, starts at actual_start
        ongoing_overdue = WorkSnapshot(
            work_id=4,
            section_id=1,
            department_id=1,
            work_type=wt,
            status="ONGOING",
            closure_level="FULL",
            requested_start=date(2026, 8, 1),
            requested_end=date(2026, 8, 5),
            approved_start=date(2026, 8, 1),
            approved_end=date(2026, 8, 5),
            actual_start=date(2026, 8, 2),
        )
        self.assertEqual(
            physical_occupancy(ongoing_overdue, today=today),
            DateRange(date(2026, 8, 2), today),
        )

        for terminal_status, kwargs in (
            (
                "COMPLETED",
                {
                    "approved_start": date(2026, 8, 1),
                    "approved_end": date(2026, 8, 5),
                    "actual_start": date(2026, 8, 1),
                    "actual_end": date(2026, 8, 5),
                },
            ),
            ("REJECTED", {}),
            ("CANCELLED", {"cancellation_kind": "WITHDRAWN_PENDING"}),
            (
                "CANCELLED",
                {
                    "cancellation_kind": "CANCELLED_APPROVED",
                    "approved_start": date(2026, 8, 1),
                    "approved_end": date(2026, 8, 5),
                },
            ),
        ):
            terminal = WorkSnapshot(
                work_id=5,
                section_id=1,
                department_id=1,
                work_type=wt,
                status=terminal_status,
                closure_level="NONE",
                requested_start=date(2026, 8, 1),
                requested_end=date(2026, 8, 5),
                **kwargs,
            )
            self.assertIsNone(physical_occupancy(terminal, today=today))

    def test_approved_occupancy_uses_approved_dates_not_requested_dates(self) -> None:
        wt = WorkTypeInfo(work_type_id=1, code="EXCAVATION", resurfaces=False, excavates=True)
        today = date(2026, 8, 1)

        def approved(requested: tuple[date, date], window: tuple[date, date], revised_end: date | None = None) -> WorkSnapshot:
            return WorkSnapshot(
                work_id=30,
                section_id=1,
                department_id=1,
                work_type=wt,
                status="APPROVED",
                closure_level="NONE",
                requested_start=requested[0],
                requested_end=requested[1],
                approved_start=window[0],
                approved_end=window[1],
                revised_end=revised_end,
            )

        # Approved window starts after the requested start (and ends later).
        later = approved((date(2026, 8, 10), date(2026, 8, 14)), (date(2026, 8, 12), date(2026, 8, 15)))
        self.assertEqual(
            physical_occupancy(later, today=today),
            DateRange(date(2026, 8, 12), date(2026, 8, 15)),
        )
        self.assertNotEqual(
            physical_occupancy(later, today=today),
            DateRange(later.requested_start, later.requested_end),
        )

        # Approved window starts before the requested start.
        earlier = approved((date(2026, 8, 20), date(2026, 8, 25)), (date(2026, 8, 12), date(2026, 8, 15)))
        self.assertEqual(
            physical_occupancy(earlier, today=today),
            DateRange(date(2026, 8, 12), date(2026, 8, 15)),
        )

        # Revised end extends the approved window; requested dates remain irrelevant.
        extended = approved(
            (date(2026, 8, 10), date(2026, 8, 13)),
            (date(2026, 8, 12), date(2026, 8, 15)),
            revised_end=date(2026, 8, 18),
        )
        self.assertEqual(
            physical_occupancy(extended, today=today),
            DateRange(date(2026, 8, 12), date(2026, 8, 18)),
        )

    def test_ongoing_occupancy_boundaries(self) -> None:
        wt = WorkTypeInfo(work_type_id=1, code="EXCAVATION", resurfaces=False, excavates=True)

        def ongoing(approved_end: date, actual_start: date, revised_end: date | None = None) -> WorkSnapshot:
            return WorkSnapshot(
                work_id=31,
                section_id=1,
                department_id=1,
                work_type=wt,
                status="ONGOING",
                closure_level="PARTIAL",
                requested_start=date(2026, 8, 1),
                requested_end=date(2026, 8, 3),
                approved_start=date(2026, 8, 5),
                approved_end=approved_end,
                revised_end=revised_end,
                actual_start=actual_start,
            )

        # today == effective end: not overdue, ends exactly on effective end.
        self.assertEqual(
            physical_occupancy(ongoing(date(2026, 8, 12), date(2026, 8, 7)), today=date(2026, 8, 12)),
            DateRange(date(2026, 8, 7), date(2026, 8, 12)),
        )
        # today one day past the effective end: overdue, extends to today.
        self.assertEqual(
            physical_occupancy(ongoing(date(2026, 8, 12), date(2026, 8, 7)), today=date(2026, 8, 13)),
            DateRange(date(2026, 8, 7), date(2026, 8, 13)),
        )
        # Overdue past a revised end: extends from actual_start to today, not to either planned end.
        self.assertEqual(
            physical_occupancy(ongoing(date(2026, 8, 8), date(2026, 8, 6), revised_end=date(2026, 8, 10)), today=date(2026, 8, 20)),
            DateRange(date(2026, 8, 6), date(2026, 8, 20)),
        )
        # Not yet due, and today precedes actual_start: end stays at the effective end.
        self.assertEqual(
            physical_occupancy(ongoing(date(2026, 8, 12), date(2026, 8, 7)), today=date(2026, 8, 1)),
            DateRange(date(2026, 8, 7), date(2026, 8, 12)),
        )
