"""Deterministic section planning over the shared pure-Python foundation.

Rule edges are (before_type_id, after_type_id) pairs. Protection-dependent
requests require the protection integration and currently fail explicitly.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Literal

from .clashes import find_conflicts
from .contracts import DateRange, PolicyConfig, SectionHistory, WorkSnapshot
from .lifecycle import compute_end_date, physical_occupancy, ranges_overlap
from .sequencing import _detect_cycle, _topological_ranks

RuleEdges = tuple[tuple[int, int], ...]
NeedCode = Literal["DATE_CLASH_PENDING", "DATE_CLASH_APPROVED", "SEQUENCE_ORDER_VIOLATION"]
FailureCode = Literal["RULE_CYCLE", "NO_FEASIBLE_WINDOW"]
_NEED_ORDER: tuple[NeedCode, ...] = (
    "DATE_CLASH_PENDING", "DATE_CLASH_APPROVED", "SEQUENCE_ORDER_VIOLATION",
)


@dataclass(frozen=True)
class PlanPlacement:
    section_id: int
    work_id: int
    proposed_start: date
    proposed_end: date
    topological_rank: int
    rationale: str


@dataclass(frozen=True)
class PlanResult:
    """A proposal or a failure under the deterministic placement policy.

    Participant IDs are sorted and disjoint. expanded_participant_ids identifies
    works allowed to move because of sequencing expansion. It does not mean
    every listed work moved. Determine actual movement from placements by
    comparing proposed and requested dates.
    A rule cycle is detected before
    participation is analysed, so all ID lists are empty for RULE_CYCLE.
    On NO_FEASIBLE_WINDOW, infeasible_work_ids identifies the first work
    that could not be placed under the chosen greedy schedule.
    unresolved_work_ids includes that work and all not-yet-attempted works;
    those other works have not been shown infeasible. No partial placements
    are returned on failure.
    """

    section_id: int
    status: Literal["PROPOSED", "INFEASIBLE"]
    needs: tuple[NeedCode, ...]
    placements: tuple[PlanPlacement, ...] = ()
    infeasibility_code: FailureCode | None = None
    infeasibility_reason: str | None = None
    infeasible_work_ids: tuple[int, ...] = ()
    initial_participant_ids: tuple[int, ...] = ()
    expanded_participant_ids: tuple[int, ...] = ()
    unresolved_work_ids: tuple[int, ...] = ()


class ProtectionIntegrationRequired(RuntimeError):
    """A plan cannot be verified until the shared protection API is available."""


def _validate(works: tuple[WorkSnapshot, ...], section: SectionHistory) -> None:
    seen: set[int] = set()
    for work in works:
        if work.work_id is None:
            raise ValueError("Planner requires persisted work IDs")
        if work.work_id in seen:
            raise ValueError(f"Duplicate work_id: {work.work_id}")
        if work.section_id != section.section_id:
            raise ValueError(f"Work {work.work_id} belongs to another section")
        seen.add(work.work_id)


def _ancestors(edges: RuleEdges) -> dict[int, set[int]]:
    """Transitive predecessors, including types without a work instance."""
    direct: dict[int, set[int]] = defaultdict(set)
    for before, after in edges:
        direct[after].add(before)
    result: dict[int, set[int]] = {}
    for node in direct:
        found: set[int] = set()
        stack = list(direct[node])
        while stack:
            parent = stack.pop()
            if parent not in found:
                found.add(parent)
                stack.extend(direct.get(parent, ()))
        result[node] = found
    return result


def _sequence_range(work: WorkSnapshot, today: date) -> DateRange | None:
    # Completed work has no physical occupancy but its actual dates are
    # historical evidence for a sequencing prerequisite.
    if work.status == "COMPLETED":
        assert work.actual_start is not None and work.actual_end is not None
        return DateRange(work.actual_start, work.actual_end)
    return physical_occupancy(work, today=today)


def _analyse(
    works: tuple[WorkSnapshot, ...], edges: RuleEdges,
    section: SectionHistory, today: date,
) -> tuple[tuple[NeedCode, ...], set[int]]:
    needs: set[NeedCode] = set()
    participants: set[int] = set()
    by_id = {w.work_id: w for w in works}
    for conflict in find_conflicts(works, section_id=section.section_id, today=today):
        needs.add(conflict.need_code)
        for wid in (conflict.work_a_id, conflict.work_b_id):
            if by_id[wid].status == "PENDING":
                participants.add(wid)
    ancestors = _ancestors(edges)
    dated = [(w, _sequence_range(w, today)) for w in works]
    for after, after_range in dated:
        if after_range is None:
            continue
        for before, before_range in dated:
            if (before_range is None or before.work_id == after.work_id
                    or before.work_type.work_type_id not in ancestors.get(after.work_type.work_type_id, ())):
                continue
            if before.status != "PENDING" and after.status != "PENDING":
                continue
            if before_range.end_date >= after_range.start_date:
                needs.add("SEQUENCE_ORDER_VIOLATION")
                for work in (before, after):
                    if work.status == "PENDING":
                        assert work.work_id is not None
                        participants.add(work.work_id)
    return tuple(code for code in _NEED_ORDER if code in needs), participants


def evaluate_coordination_needs(
    works: tuple[WorkSnapshot, ...], rules: RuleEdges, section: SectionHistory,
    config: PolicyConfig, *, today: date,
) -> tuple[NeedCode, ...]:
    """Return date and sequencing needs in canonical order."""
    _validate(works, section)
    _detect_cycle(rules)  # validates edge IDs
    return _analyse(works, rules, section, today)[0]


def _require_protection_integration(works: tuple[WorkSnapshot, ...], section: SectionHistory,
                                    config: PolicyConfig) -> None:
    # Do not issue an apparently safe proposal when protection cannot be checked.
    # This is an integration guard, not an implementation of protection policy.
    if config.resurfacing_protection_years == 0:
        return
    active = [w for w in works if w.status in ("PENDING", "APPROVED", "ONGOING")]
    pending = [w for w in active if w.status == "PENDING"]
    history_risk = section.last_resurfaced_date is not None and any(
        w.work_type.excavates for w in pending
    )
    work_risk = any(
        a.work_id != b.work_id and a.work_type.excavates and b.work_type.resurfaces
        and (a.status == "PENDING" or b.status == "PENDING")
        for a in active for b in active
    ) or any(w.work_type.excavates and w.work_type.resurfaces for w in pending)
    if history_risk or work_risk:
        raise ProtectionIntegrationRequired(
            "Protection checks are required for these works. Integrate the agreed "
            "core.protection API before generating a proposal."
        )


def generate_plan(
    works: tuple[WorkSnapshot, ...], rules: RuleEdges, section: SectionHistory,
    config: PolicyConfig, *, today: date, horizon_days: int = 365,
) -> PlanResult:
    """Propose a forward-only sequential schedule for pending need participants.

    Unrelated pending works retain their requested ranges as constraints. The
    horizon bounds the candidate start offset from each earliest start.
    """
    _validate(works, section)
    if isinstance(horizon_days, bool) or not isinstance(horizon_days, int) or horizon_days < 0:
        raise ValueError("horizon_days must be a non-negative integer")
    cycle = _detect_cycle(rules)
    if cycle is not None:
        return PlanResult(section.section_id, "INFEASIBLE", ("SEQUENCE_ORDER_VIOLATION",),
                          infeasibility_code="RULE_CYCLE",
                          infeasibility_reason=f"Sequencing cycle: {cycle}")
    needs, participants = _analyse(works, rules, section, today)
    _require_protection_integration(works, section, config)
    if not needs:
        return PlanResult(section.section_id, "PROPOSED", ())

    ancestors = _ancestors(rules)
    nodes = {w.work_type.work_type_id for w in works}
    nodes.update(n for edge in rules for n in edge)
    ranks = dict(_topological_ranks(nodes, rules))
    by_id = {w.work_id: w for w in works}
    initial = set(participants)
    initial_types = {by_id[wid].work_type.work_type_id for wid in initial}
    # Reachability includes types with no work instances in this section.
    participants = initial | {
        w.work_id for w in works
        if w.status == "PENDING" and w.work_id is not None
        and ancestors.get(w.work_type.work_type_id, set()) & initial_types
    }
    initial_ids = tuple(sorted(initial))
    expanded_ids = tuple(sorted(participants - initial))
    remaining = set(participants)
    placed_ranges: dict[int, DateRange] = {}
    placements: list[PlanPlacement] = []
    fixed = [(w, _sequence_range(w, today)) for w in works if w.work_id not in participants]
    occupied = [
        occ for w in works if w.work_id not in participants
        if (occ := physical_occupancy(w, today=today)) is not None
    ]

    while remaining:
        eligible = [
            by_id[wid] for wid in remaining
            if not any(by_id[other].work_type.work_type_id in ancestors.get(
                by_id[wid].work_type.work_type_id, set()) for other in remaining)
        ]
        if not eligible:
            raise RuntimeError("Sequencing cycle escaped validation")
        work = min(eligible, key=lambda w: (w.requested_start, w.work_id))
        assert work.work_id is not None
        wid = work.work_id
        type_id = work.work_type.work_type_id
        predecessors = ancestors.get(type_id, set())
        # Ordinals allow an impossible bound beyond date.max/before date.min
        # without overflowing calendar arithmetic.
        earliest = max(work.requested_start.toordinal(), today.toordinal())
        latest_end = date.max.toordinal()
        for other, interval in fixed:
            if interval is None:
                continue
            other_type = other.work_type.work_type_id
            if other_type in predecessors:
                earliest = max(earliest, interval.end_date.toordinal() + 1)
            if type_id in ancestors.get(other_type, set()):
                latest_end = min(latest_end, interval.start_date.toordinal() - 1)
        # Only actual predecessors impose a sequencing lower bound.
        for other_id, interval in placed_ranges.items():
            if by_id[other_id].work_type.work_type_id in predecessors:
                earliest = max(earliest, interval.end_date.toordinal() + 1)
        duration = (work.requested_end - work.requested_start).days + 1
        candidate_day = earliest
        last_start = min(earliest + horizon_days, date.max.toordinal())
        found: DateRange | None = None
        while candidate_day <= last_start and candidate_day + duration - 1 <= latest_end:
            candidate = date.fromordinal(candidate_day)
            end = compute_end_date(candidate, duration)
            collision = next((r for r in occupied if ranges_overlap(
                candidate, end, r.start_date, r.end_date)), None)
            if collision is None:
                found = DateRange(candidate, end)
                break
            candidate_day = collision.end_date.toordinal() + 1
        if found is None:
            return PlanResult(
                section.section_id, "INFEASIBLE", needs,
                infeasibility_code="NO_FEASIBLE_WINDOW",
                infeasibility_reason=f"Work {wid} cannot fit under the deterministic placement policy and horizon",
                infeasible_work_ids=(wid,),
                initial_participant_ids=initial_ids,
                expanded_participant_ids=expanded_ids,
                unresolved_work_ids=tuple(sorted(remaining)),
            )
        occupied.append(found)
        placed_ranges[wid] = found
        if wid in initial or (found.start_date, found.end_date) != (
            work.requested_start, work.requested_end
        ):
            placements.append(PlanPlacement(section.section_id, wid, found.start_date,
                                            found.end_date, ranks[type_id],
                                            "Earliest eligible sequential placement"))
        remaining.remove(wid)
    placements.sort(key=lambda p: (p.proposed_start, p.proposed_end, p.work_id))
    return PlanResult(section.section_id, "PROPOSED", needs, tuple(placements),
                      initial_participant_ids=initial_ids,
                      expanded_participant_ids=expanded_ids)
