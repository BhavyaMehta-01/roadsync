"""Planner integration tests using the merged shared contracts."""
from __future__ import annotations

import random
import unittest
from datetime import date

from core.contracts import PolicyConfig, SectionHistory, WorkSnapshot, WorkTypeInfo
from core.planner import ProtectionIntegrationRequired, evaluate_coordination_needs, generate_plan

TODAY = date(2026, 6, 1)
SECTION = SectionHistory(10)
CONFIG = PolicyConfig()


def day(n: int) -> date:
    return date(2026, 6, n)


def work(wid: int | None, kind: int, start: int, end: int, *,
         status: str = "PENDING", actual: int | None = None,
         excavates: bool = False, resurfaces: bool = False,
         section: int = 10) -> WorkSnapshot:
    fixed = status in ("APPROVED", "ONGOING", "COMPLETED")
    return WorkSnapshot(
        work_id=wid, section_id=section, department_id=1,
        work_type=WorkTypeInfo(kind, f"TYPE_{kind}", resurfaces, excavates),
        status=status, closure_level="PARTIAL",
        requested_start=day(start), requested_end=day(end),
        approved_start=day(start) if fixed else None,
        approved_end=day(end) if fixed else None,
        actual_start=day(actual if actual is not None else start)
        if status in ("ONGOING", "COMPLETED") else None,
        actual_end=day(end) if status == "COMPLETED" else None,
    )


def plan(works, edges=(), **kwargs):
    return generate_plan(tuple(works), tuple(edges), SECTION, CONFIG, today=TODAY, **kwargs)


def placements(result):
    return {p.work_id: (p.proposed_start, p.proposed_end) for p in result.placements}


class PlannerTests(unittest.TestCase):
    def test_empty_and_no_coordination(self):
        for works in ((), (work(1, 1, 1, 2), work(2, 2, 4, 5))):
            result = plan(works)
            self.assertEqual((result.status, result.needs, result.placements),
                             ("PROPOSED", (), ()))

    def test_clashes_are_scheduled_sequentially_preserving_duration(self):
        result = plan((work(2, 2, 1, 3), work(1, 1, 1, 2)))
        self.assertEqual(result.needs, ("DATE_CLASH_PENDING",))
        self.assertEqual(placements(result), {1: (day(1), day(2)), 2: (day(3), day(5))})

    def test_fixed_approved_work_does_not_move(self):
        result = plan((work(1, 1, 1, 4, status="APPROVED"), work(2, 2, 2, 3)))
        self.assertEqual(result.needs, ("DATE_CLASH_APPROVED",))
        self.assertEqual(placements(result), {2: (day(5), day(6))})

    def test_overdue_ongoing_is_fixed_through_today(self):
        result = generate_plan(
            (work(1, 1, 1, 3, status="ONGOING", actual=2), work(2, 2, 4, 5)),
            (), SECTION, CONFIG, today=day(8))
        self.assertEqual(placements(result), {2: (day(9), day(10))})

    def test_transitive_missing_intermediate(self):
        result = plan((work(1, 1, 4, 5), work(2, 3, 1, 2)), ((1, 2), (2, 3)))
        self.assertIn("SEQUENCE_ORDER_VIOLATION", result.needs)
        self.assertEqual(placements(result), {1: (day(4), day(5)), 2: (day(6), day(7))})

    def test_all_instances_precede_successor(self):
        result = plan((work(1, 1, 1, 2), work(2, 1, 3, 5), work(3, 2, 2, 3)), ((1, 2),))
        by_id = placements(result)
        self.assertLess(by_id[1][1], by_id[3][0])
        self.assertLess(by_id[2][1], by_id[3][0])

    def test_strict_boundary_is_a_violation(self):
        needs = evaluate_coordination_needs(
            (work(1, 1, 1, 3), work(2, 2, 3, 4)), ((1, 2),),
            SECTION, CONFIG, today=TODAY)
        self.assertEqual(needs, ("DATE_CLASH_PENDING", "SEQUENCE_ORDER_VIOLATION"))

    def test_fixed_successor_can_make_plan_infeasible(self):
        result = plan((work(1, 1, 1, 2), work(2, 2, 1, 3, status="APPROVED")), ((1, 2),))
        self.assertEqual(result.status, "INFEASIBLE")
        self.assertEqual(result.infeasibility_code, "NO_FEASIBLE_WINDOW")
        self.assertEqual(result.placements, ())

    def test_completed_predecessor_uses_actual_dates_without_occupying_section(self):
        result = plan((work(1, 1, 1, 2, status="COMPLETED"),
                       work(2, 2, 1, 2), work(3, 3, 1, 2)), ((1, 2),))
        self.assertGreater(placements(result)[2][0], day(2))
        self.assertNotIn(1, placements(result))

    def test_d23_excludes_unrelated_pending(self):
        result = plan((work(1, 1, 1, 2), work(2, 2, 2, 3), work(3, 3, 8, 9)))
        self.assertEqual(set(placements(result)), {1, 2})

    def test_unrelated_pending_still_occupies_its_requested_range(self):
        result = plan((work(1, 1, 1, 2), work(2, 2, 2, 3),
                       work(3, 3, 4, 6)))
        # Work 3 does not clash in the original schedule.
        self.assertEqual(set(placements(result)), {1, 2})
        # Work 3 is independent in the original schedule and remains fixed.
        self.assertEqual(placements(result)[2], (day(7), day(8)))

    def test_eligible_tie_break_does_not_use_topological_rank(self):
        result = plan((work(10, 1, 1, 1, status="COMPLETED"),
                       work(3, 3, 2, 3), work(4, 4, 2, 3)), ((1, 2), (2, 3)))
        self.assertEqual(placements(result)[3], (day(2), day(3)))
        self.assertEqual(placements(result)[4], (day(4), day(5)))

    def test_cycle_and_invalid_edges(self):
        result = plan((work(1, 1, 1, 2), work(2, 2, 2, 3)), ((1, 2), (2, 1)))
        self.assertEqual((result.status, result.infeasibility_code), ("INFEASIBLE", "RULE_CYCLE"))
        with self.assertRaises(ValueError):
            plan((), ((0, 1),))

    def test_invalid_inputs(self):
        for works in ((work(None, 1, 1, 2),),
                      (work(1, 1, 1, 2), work(1, 2, 3, 4)),
                      (work(1, 1, 1, 2, section=11),)):
            with self.assertRaises(ValueError):
                plan(works)
        for horizon in (-1, True, 1.5):
            with self.assertRaises(ValueError):
                plan((), horizon_days=horizon)

    def test_horizon_is_bounded(self):
        result = plan((work(1, 1, 1, 3, status="APPROVED"), work(2, 2, 1, 2)),
                      horizon_days=0)
        self.assertEqual(result.status, "INFEASIBLE")

    def test_deterministic_under_input_and_rule_permutations(self):
        works = [work(1, 1, 1, 2), work(2, 2, 1, 2), work(3, 3, 1, 2)]
        edges = [(1, 3), (2, 3)]
        expected = plan(works, edges)
        rng = random.Random(44)
        for _ in range(20):
            rng.shuffle(works)
            rng.shuffle(edges)
            self.assertEqual(plan(works, edges), expected)

    def test_protection_dependent_plans_fail_explicitly(self):
        section = SectionHistory(10, day(1))
        with self.assertRaises(ProtectionIntegrationRequired):
            generate_plan((work(1, 1, 2, 3, excavates=True),), (),
                          section, CONFIG, today=TODAY)
        with self.assertRaises(ProtectionIntegrationRequired):
            plan((work(1, 1, 1, 2, resurfaces=True),
                  work(2, 2, 2, 3, excavates=True)))

    def test_zero_protection_years_allows_date_planning(self):
        result = generate_plan((work(1, 1, 1, 2, excavates=True),
                                work(2, 2, 1, 2)), (),
                               SectionHistory(10, day(1)),
                               PolicyConfig(resurfacing_protection_years=0), today=TODAY)
        self.assertEqual(result.status, "PROPOSED")
