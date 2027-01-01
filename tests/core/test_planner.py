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

    def test_seeded_schedule_invariants(self):
        from core.lifecycle import physical_occupancy, ranges_overlap

        rng = random.Random(271828)
        for case in range(150):
            works = []
            for wid in range(1, rng.randint(2, 7)):
                start = rng.randint(1, 16)
                end = start + rng.randint(0, 4)
                status = rng.choices(
                    ["PENDING", "APPROVED", "ONGOING", "COMPLETED", "REJECTED"],
                    [8, 3, 2, 1, 1],
                )[0]
                works.append(work(wid, rng.randint(1, 4), start, end, status=status))
            types = list(range(1, 5))
            rng.shuffle(types)
            edges = tuple((types[i], types[j]) for i in range(4)
                          for j in range(i + 1, 4) if rng.random() < 0.3)
            with self.subTest(case=case):
                result = plan(works, edges, horizon_days=30)
                self.assertEqual(result, plan(reversed(works), reversed(edges), horizon_days=30))
                if result.status == "INFEASIBLE":
                    self.assertEqual(result.placements, ())
                    continue

                assigned = placements(result)
                self.assertEqual(len(assigned), len(result.placements))
                occupied = {}
                sequence_dates = {}
                for item in works:
                    if item.work_id in assigned:
                        start, end = assigned[item.work_id]
                        self.assertEqual(item.status, "PENDING")
                        self.assertGreaterEqual(start, max(TODAY, item.requested_start))
                        self.assertEqual(end - start, item.requested_end - item.requested_start)
                        occupied[item.work_id] = (start, end)
                        sequence_dates[item.work_id] = (start, end)
                    else:
                        interval = physical_occupancy(item, today=TODAY)
                        if interval:
                            occupied[item.work_id] = (interval.start_date, interval.end_date)
                            sequence_dates[item.work_id] = occupied[item.work_id]
                        elif item.status == "COMPLETED":
                            sequence_dates[item.work_id] = (item.actual_start, item.actual_end)

                for a, (start_a, end_a) in occupied.items():
                    for b, (start_b, end_b) in occupied.items():
                        if a < b and (a in assigned or b in assigned):
                            self.assertFalse(ranges_overlap(start_a, end_a, start_b, end_b))

                reachable = set(edges)
                for via in range(1, 5):
                    reachable |= {(a, b) for a, x in reachable for y, b in reachable
                                  if x == via == y}
                for before in works:
                    for after in works:
                        if before.work_id not in assigned and after.work_id not in assigned:
                            continue
                        if (before.work_type.work_type_id, after.work_type.work_type_id) not in reachable:
                            continue
                        if before.work_id in sequence_dates and after.work_id in sequence_dates:
                            self.assertLess(sequence_dates[before.work_id][1],
                                            sequence_dates[after.work_id][0])

    def test_f1_forward_expansion_moves_successor(self):
        works = (work(1, 1, 1, 3), work(2, 2, 5, 6),
                 work(3, 3, 1, 4, status="APPROVED"))
        result = plan(works, ((1, 2),))
        self.assertEqual(result.status, "PROPOSED")
        self.assertEqual(placements(result), {1: (day(5), day(7)), 2: (day(8), day(9))})

    def test_forward_closure_includes_all_instances_and_missing_types(self):
        works = (work(1, 1, 1, 3), work(2, 3, 5, 6), work(4, 3, 7, 8),
                 work(5, 4, 9, 10), work(3, 9, 1, 4, status="APPROVED"),
                 work(6, 8, 20, 21))
        edges = ((1, 2), (2, 3), (3, 4))
        result = plan(works, edges)
        self.assertEqual(result.status, "PROPOSED")
        self.assertEqual(placements(result), {
            1: (day(5), day(7)), 2: (day(8), day(9)),
            4: (day(10), day(11)), 5: (day(12), day(13)),
        })
        self.assertNotIn(6, placements(result))
        self.assertEqual(result, plan(reversed(works), reversed(edges)))

    def test_fixed_descendants_are_never_moved(self):
        works = (work(1, 1, 1, 2), work(2, 9, 1, 3, status="APPROVED"),
                 work(3, 2, 8, 9, status="APPROVED"),
                 work(4, 2, 11, 12, status="ONGOING"),
                 work(5, 2, 14, 15, status="COMPLETED"))
        result = plan(works, ((1, 2),))
        self.assertEqual(result.status, "PROPOSED")
        self.assertEqual(placements(result), {1: (day(4), day(5))})

    def test_expanded_unchanged_work_is_omitted(self):
        result = plan((work(1, 1, 1, 2), work(2, 2, 10, 11),
                       work(3, 3, 1, 3, status="APPROVED")), ((1, 2),))
        self.assertEqual(placements(result), {1: (day(4), day(5))})

    def test_unrelated_participants_are_not_artificially_serialized(self):
        result = plan((work(1, 1, 1, 2), work(2, 2, 3, 3),
                       work(3, 3, 1, 3, status="APPROVED"),
                       work(4, 4, 5, 10, status="APPROVED")))
        self.assertEqual(placements(result), {1: (day(11), day(12)), 2: (day(4), day(4))})

    def test_collision_does_not_expand_unrelated_pending(self):
        result = plan((work(1, 1, 1, 2), work(2, 9, 1, 3, status="APPROVED"),
                       work(3, 3, 4, 5)))
        self.assertEqual(placements(result), {1: (day(6), day(7))})

    def test_successor_requested_earlier_still_follows_predecessor(self):
        result = plan((work(1, 1, 8, 9), work(2, 2, 1, 2)), ((1, 2),))
        self.assertEqual(placements(result), {1: (day(8), day(9)), 2: (day(10), day(11))})

    def test_expansion_respects_fixed_successor_and_reports_only_failed_work(self):
        result = plan((work(1, 1, 1, 2), work(2, 2, 4, 5),
                       work(3, 9, 1, 3, status="APPROVED"),
                       work(4, 3, 6, 7, status="APPROVED")), ((1, 2), (2, 3)))
        self.assertEqual(result.status, "INFEASIBLE")
        self.assertEqual(result.infeasible_work_ids, (2,))
        self.assertEqual(result.placements, ())

    def test_d10_greedy_policy_can_miss_a_feasible_reordering(self):
        # D-10 chooses work 1 first. Choosing work 2 first could instead
        # leave work 2 on day 2 and move work 1 to days 6–8.
        result = plan((work(1, 1, 1, 3), work(2, 2, 2, 2),
                       work(3, 3, 4, 5, status="APPROVED")), ((2, 3),))
        self.assertEqual(result.status, "INFEASIBLE")
        self.assertEqual(result.infeasible_work_ids, (2,))
        self.assertIn("deterministic placement policy", result.infeasibility_reason)

    def test_result_distinguishes_initial_and_expanded_participants(self):
        works = (work(1, 1, 1, 3), work(2, 2, 5, 6),
                 work(4, 3, 12, 13), work(5, 8, 20, 21),
                 work(3, 9, 1, 4, status="APPROVED"))
        edges = ((1, 2), (2, 3))
        result = plan(works, edges)
        self.assertEqual(result.status, "PROPOSED")
        self.assertEqual(result.initial_participant_ids, (1,))
        self.assertEqual(result.expanded_participant_ids, (2, 4))
        self.assertEqual(result.unresolved_work_ids, ())
        self.assertEqual(result.infeasible_work_ids, ())
        # Work 4 is a participant even though its requested dates remain valid.
        self.assertNotIn(4, placements(result))
        self.assertNotIn(5, placements(result))
        self.assertEqual(result, plan(reversed(works), reversed(edges)))

    def test_failure_distinguishes_failed_work_from_unattempted_descendants(self):
        works = (work(1, 1, 1, 2), work(2, 2, 4, 5), work(5, 5, 9, 10),
                 work(3, 9, 1, 3, status="APPROVED"),
                 work(4, 3, 6, 7, status="APPROVED"))
        edges = ((1, 2), (2, 3), (1, 5))
        result = plan(works, edges)
        self.assertEqual(result.status, "INFEASIBLE")
        self.assertEqual(result.initial_participant_ids, (1,))
        self.assertEqual(result.expanded_participant_ids, (2, 5))
        self.assertEqual(result.infeasible_work_ids, (2,))
        self.assertEqual(result.unresolved_work_ids, (2, 5))
        self.assertEqual(result.placements, ())
        self.assertEqual(result, plan(reversed(works), reversed(edges)))

    def test_cycle_has_no_computed_participant_or_failure_ids(self):
        result = plan((work(1, 1, 1, 2), work(2, 2, 2, 3)), ((1, 2), (2, 1)))
        self.assertEqual(result.infeasibility_code, "RULE_CYCLE")
        self.assertEqual(result.initial_participant_ids, ())
        self.assertEqual(result.expanded_participant_ids, ())
        self.assertEqual(result.infeasible_work_ids, ())
        self.assertEqual(result.unresolved_work_ids, ())

    def test_no_coordination_has_empty_participant_ids(self):
        result = plan((work(1, 1, 1, 2),))
        self.assertEqual(result.initial_participant_ids, ())
        self.assertEqual(result.expanded_participant_ids, ())
        self.assertEqual(result.unresolved_work_ids, ())

    def test_d10_same_start_uses_work_id(self):
        result = plan((work(9, 1, 1, 2), work(2, 2, 1, 2)))
        self.assertEqual(placements(result), {2: (day(1), day(2)), 9: (day(3), day(4))})

    def test_d10_requested_start_precedes_id(self):
        result = plan((work(2, 2, 2, 3), work(9, 1, 1, 3)))
        self.assertEqual(placements(result), {9: (day(1), day(3)), 2: (day(4), day(5))})

    def test_d10_eligible_start_precedes_sequencing_rank(self):
        result = plan((work(10, 10, 1, 1, status="COMPLETED"),
                       work(9, 12, 3, 4), work(2, 1, 4, 5)), ((10, 11), (11, 12)))
        self.assertEqual(placements(result), {9: (day(3), day(4)), 2: (day(5), day(6))})
        ranks = {p.work_id: p.topological_rank for p in result.placements}
        self.assertGreater(ranks[9], ranks[2])

    def test_past_requested_start_is_bounded_by_today(self):
        result = generate_plan((work(1, 1, 1, 2),
                                work(2, 2, 1, 3, status="APPROVED")),
                               (), SECTION, CONFIG, today=day(5), horizon_days=0)
        self.assertEqual(placements(result), {1: (day(5), day(6))})

    def test_horizon_includes_last_start_and_excludes_next_day(self):
        works = (work(1, 1, 1, 2), work(2, 2, 1, 3, status="APPROVED"))
        for horizon, status in ((2, "INFEASIBLE"), (3, "PROPOSED"), (4, "PROPOSED")):
            with self.subTest(horizon=horizon):
                result = plan(works, horizon_days=horizon)
                self.assertEqual(result.status, status)
                if status == "PROPOSED":
                    self.assertEqual(placements(result), {1: (day(4), day(5))})
                else:
                    self.assertEqual(result.infeasible_work_ids, (1,))

    def test_completed_successor_requires_strict_end_before_start(self):
        # A completed successor supplies historical sequencing bounds, even
        # though it does not occupy the section.
        for successor_start, status in ((3, "INFEASIBLE"), (4, "PROPOSED")):
            with self.subTest(successor_start=successor_start):
                result = plan((work(1, 1, 1, 2),
                               work(2, 9, 1, 1, status="APPROVED"),
                               work(3, 2, successor_start, 5, status="COMPLETED")),
                              ((1, 2),))
                self.assertEqual(result.status, status)
                if status == "PROPOSED":
                    self.assertEqual(placements(result), {1: (day(2), day(3))})
                else:
                    self.assertEqual(result.infeasible_work_ids, (1,))

    def test_inclusive_clashes_and_strict_sequence_boundary(self):
        first = work(1, 1, 1, 3)
        for start, expected in ((3, ("DATE_CLASH_PENDING", "SEQUENCE_ORDER_VIOLATION")),
                                (4, ())):
            with self.subTest(start=start):
                needs = evaluate_coordination_needs(
                    (first, work(2, 2, start, 5)), ((1, 2),),
                    SECTION, CONFIG, today=TODAY)
                self.assertEqual(needs, expected)

    def test_multiple_initial_and_expanded_ids_are_sorted_and_disjoint(self):
        works = (work(9, 1, 1, 3), work(7, 8, 2, 3),
                 work(4, 2, 8, 9), work(2, 3, 12, 13))
        result = plan(works, ((1, 2), (2, 3)))
        self.assertEqual(result.status, "PROPOSED")
        self.assertEqual(result.initial_participant_ids, (7, 9))
        self.assertEqual(result.expanded_participant_ids, (2, 4))
        self.assertTrue(set(result.initial_participant_ids).isdisjoint(result.expanded_participant_ids))
        self.assertEqual(result.unresolved_work_ids, ())
        self.assertEqual(result.infeasible_work_ids, ())
        self.assertEqual(result, plan(reversed(works), ((2, 3), (1, 2))))
