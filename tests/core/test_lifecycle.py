"""Unit tests for independent date helpers in `core/lifecycle.py`."""
from datetime import date
import unittest

from core.lifecycle import (
    compute_end_date,
    effective_end,
    has_short_notice,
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
