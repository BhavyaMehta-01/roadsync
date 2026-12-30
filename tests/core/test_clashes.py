"""Unit tests for `core/clashes.py`.

When upstream `core/contracts.py` and `core/lifecycle.py` are not yet merged
into the repository, these tests skip cleanly during repository discovery and
can be executed provisionally via an external fixture harness.
"""
from __future__ import annotations

import random
import unittest
from datetime import date

try:
    from core.clashes import find_conflicts
    from core.contracts import DateRange, WorkSnapshot, WorkTypeInfo

    _HAS_UPSTREAM_CORE = True
except ImportError:
    _HAS_UPSTREAM_CORE = False


TODAY = date(2026, 6, 1)


def _make_work(
    work_id: int | None,
    *,
    section_id: int = 10,
    status: str = "PENDING",
    requested_start: date = date(2026, 6, 1),
    requested_end: date = date(2026, 6, 5),
    approved_start: date | None = None,
    approved_end: date | None = None,
    revised_end: date | None = None,
    actual_start: date | None = None,
    actual_end: date | None = None,
) -> "WorkSnapshot":
    work_type = WorkTypeInfo(
        work_type_id=1,
        code="WATER",
        resurfaces=False,
        excavates=True,
    )
    return WorkSnapshot(
        work_id=work_id,
        section_id=section_id,
        department_id=1,
        work_type=work_type,
        status=status,
        closure_level="PARTIAL",
        requested_start=requested_start,
        requested_end=requested_end,
        approved_start=approved_start,
        approved_end=approved_end,
        revised_end=revised_end,
        actual_start=actual_start,
        actual_end=actual_end,
    )


@unittest.skipUnless(
    _HAS_UPSTREAM_CORE,
    "Awaiting upstream core/contracts.py and core/lifecycle.py (D-01, D-02, D-13)",
)
class FindConflictsTests(unittest.TestCase):
    """Provisional tests aligned with draft `CORE_INTERFACE_CONTRACT.md`."""

    def test_inclusive_touching_boundary_and_non_overlapping(self) -> None:
        w1 = _make_work(1, requested_start=date(2026, 6, 5), requested_end=date(2026, 6, 10))
        w2 = _make_work(2, requested_start=date(2026, 6, 10), requested_end=date(2026, 6, 12))
        w3 = _make_work(3, requested_start=date(2026, 6, 13), requested_end=date(2026, 6, 15))

        conflicts = find_conflicts((w1, w2, w3), section_id=10, today=TODAY)
        self.assertEqual(len(conflicts), 1)
        c = conflicts[0]
        self.assertEqual((c.section_id, c.work_a_id, c.work_b_id), (10, 1, 2))
        self.assertEqual(c.overlap_range, DateRange(date(2026, 6, 10), date(2026, 6, 10)))
        self.assertEqual(c.need_code, "DATE_CLASH_PENDING")

    def test_revised_end_extending_and_shortening(self) -> None:
        approved_ext = _make_work(
            1,
            status="APPROVED",
            requested_start=date(2026, 6, 1),
            requested_end=date(2026, 6, 5),
            approved_start=date(2026, 6, 1),
            approved_end=date(2026, 6, 5),
            revised_end=date(2026, 6, 9),
        )
        pending_hit = _make_work(
            2,
            status="PENDING",
            requested_start=date(2026, 6, 8),
            requested_end=date(2026, 6, 12),
        )
        conflicts = find_conflicts((approved_ext, pending_hit), section_id=10, today=TODAY)
        self.assertEqual(len(conflicts), 1)
        self.assertEqual(conflicts[0].overlap_range, DateRange(date(2026, 6, 8), date(2026, 6, 9)))
        self.assertEqual(conflicts[0].need_code, "DATE_CLASH_APPROVED")

        approved_short = _make_work(
            3,
            status="APPROVED",
            requested_start=date(2026, 6, 1),
            requested_end=date(2026, 6, 10),
            approved_start=date(2026, 6, 1),
            approved_end=date(2026, 6, 10),
            revised_end=date(2026, 6, 4),
        )
        pending_miss = _make_work(
            4,
            status="PENDING",
            requested_start=date(2026, 6, 5),
            requested_end=date(2026, 6, 8),
        )
        self.assertEqual(find_conflicts((approved_short, pending_miss), section_id=10, today=TODAY), ())

    def test_mismatched_section_raises_value_error(self) -> None:
        w1 = _make_work(1, section_id=10)
        w2 = _make_work(2, section_id=20)
        with self.assertRaises(ValueError):
            find_conflicts((w1, w2), section_id=10, today=TODAY)

    def test_status_filtering_and_approved_pair_exclusion(self) -> None:
        pending = _make_work(1, status="PENDING", requested_start=date(2026, 6, 1), requested_end=date(2026, 6, 5))
        approved = _make_work(
            2,
            status="APPROVED",
            requested_start=date(2026, 6, 3),
            requested_end=date(2026, 6, 7),
            approved_start=date(2026, 6, 3),
            approved_end=date(2026, 6, 7),
        )
        ongoing = _make_work(
            3,
            status="ONGOING",
            requested_start=date(2026, 5, 25),
            requested_end=date(2026, 6, 4),
            approved_start=date(2026, 5, 25),
            approved_end=date(2026, 6, 4),
            actual_start=date(2026, 5, 25),
        )
        completed = _make_work(
            4,
            status="COMPLETED",
            requested_start=date(2026, 5, 1),
            requested_end=date(2026, 5, 10),
            approved_start=date(2026, 5, 1),
            approved_end=date(2026, 5, 10),
            actual_start=date(2026, 5, 1),
            actual_end=date(2026, 5, 10),
        )
        cancelled = _make_work(5, status="CANCELLED", requested_start=date(2026, 6, 1), requested_end=date(2026, 6, 5))
        rejected = _make_work(6, status="REJECTED", requested_start=date(2026, 6, 1), requested_end=date(2026, 6, 5))

        conflicts = find_conflicts(
            (pending, approved, ongoing, completed, cancelled, rejected),
            section_id=10,
            today=TODAY,
        )
        pairs = [(c.work_a_id, c.work_b_id, c.need_code) for c in conflicts]
        self.assertEqual(
            pairs,
            [
                (1, 3, "DATE_CLASH_APPROVED"),
                (1, 2, "DATE_CLASH_APPROVED"),
            ],
        )

    def test_target_work_id_filtering(self) -> None:
        w1 = _make_work(1, requested_start=date(2026, 6, 1), requested_end=date(2026, 6, 4))
        w2 = _make_work(2, requested_start=date(2026, 6, 3), requested_end=date(2026, 6, 6))
        w3 = _make_work(3, requested_start=date(2026, 6, 5), requested_end=date(2026, 6, 8))

        filtered = find_conflicts((w1, w2, w3), section_id=10, today=TODAY, target_work_id=1)
        self.assertEqual(len(filtered), 1)
        self.assertEqual((filtered[0].work_a_id, filtered[0].work_b_id), (1, 2))

    def test_invalid_inputs_rejected(self) -> None:
        valid = _make_work(1)
        with self.assertRaises(ValueError):
            find_conflicts((valid,), section_id=0, today=TODAY)
        with self.assertRaises(ValueError):
            find_conflicts((valid,), section_id=10, today=TODAY, target_work_id=0)
        with self.assertRaises(ValueError):
            find_conflicts((_make_work(None),), section_id=10, today=TODAY)
        with self.assertRaises(ValueError):
            find_conflicts((_make_work(0),), section_id=10, today=TODAY)
        with self.assertRaises(ValueError):
            find_conflicts((_make_work(1), _make_work(1)), section_id=10, today=TODAY)

    def test_deterministic_ordering_across_shuffled_inputs(self) -> None:
        works = [
            _make_work(4, requested_start=date(2026, 6, 2), requested_end=date(2026, 6, 5)),
            _make_work(2, requested_start=date(2026, 6, 3), requested_end=date(2026, 6, 6)),
            _make_work(1, requested_start=date(2026, 6, 1), requested_end=date(2026, 6, 4)),
            _make_work(3, requested_start=date(2026, 6, 2), requested_end=date(2026, 6, 5)),
        ]
        expected = find_conflicts(tuple(works), section_id=10, today=TODAY)
        rng = random.Random(123)
        for _ in range(5):
            shuffled = works[:]
            rng.shuffle(shuffled)
            self.assertEqual(find_conflicts(tuple(shuffled), section_id=10, today=TODAY), expected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
