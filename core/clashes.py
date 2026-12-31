"""Provisional pure-Python clash detection for RoadSync (`core/clashes.py`).

STATUS: PROVISIONAL — Awaiting shared contract ratification and upstream
`core/contracts.py` + `core/lifecycle.py` integration.

Draft contract & decision assumptions documented here:
- [PROVISIONAL D-01]: Uses frozen `@dataclass(frozen=True)` projections
  (`WorkSnapshot`, `DateRange`, `ConflictItem`) from `core/contracts.py`.
- [PROVISIONAL D-02]: Raises `ValueError` for invalid programmer inputs
  (`section_id <= 0`, `target_work_id <= 0`, `w.section_id != section_id`,
  `work_id is None`, `work_id <= 0`, duplicate `work_id`).
- [PROVISIONAL D-13]: Imports shared types from `.contracts` and delegates
  occupancy and overlap checks to `.lifecycle.physical_occupancy` and
  `.lifecycle.ranges_overlap` (single source of truth).
- [PROVISIONAL D-20 / D-21]: Occupancy interval semantics (including `ONGOING`
  start date and overdue `ONGOING` extension to `today`) are delegated to
  `lifecycle.physical_occupancy(work, today=today)`.
- [PROVISIONAL D-22]: Evaluates `PENDING` vs `PENDING` (`DATE_CLASH_PENDING`)
  and `PENDING` vs `APPROVED`/`ONGOING` (`DATE_CLASH_APPROVED`) pairs only.
  Ignores terminal works (`physical_occupancy` returns `None`) and ignores
  `APPROVED`/`ONGOING` vs `APPROVED`/`ONGOING` pairs. Supports optional
  `target_work_id` filtering.
"""
from __future__ import annotations

from datetime import date
from typing import Literal

from .contracts import ConflictItem, DateRange, WorkSnapshot, WorkStatus
from .lifecycle import physical_occupancy, ranges_overlap

_ClashNeedCode = Literal["DATE_CLASH_PENDING", "DATE_CLASH_APPROVED"]


def _classify_clash_pair(
    status_a: WorkStatus,
    status_b: WorkStatus,
) -> _ClashNeedCode | None:
    """Return coordination need code for a clash pair, or None if excluded.

    [PROVISIONAL D-22]: Only `PENDING` vs `PENDING` and `PENDING` vs
    `APPROVED`/`ONGOING` pairs are reported as coordination clashes.
    `APPROVED`/`ONGOING` vs `APPROVED`/`ONGOING` pairs are excluded.
    """
    if status_a == "PENDING" and status_b == "PENDING":
        return "DATE_CLASH_PENDING"
    if status_a == "PENDING" and status_b in ("APPROVED", "ONGOING"):
        return "DATE_CLASH_APPROVED"
    if status_b == "PENDING" and status_a in ("APPROVED", "ONGOING"):
        return "DATE_CLASH_APPROVED"
    return None


def find_conflicts(
    works: tuple[WorkSnapshot, ...],
    *,
    section_id: int,
    today: date,
    target_work_id: int | None = None,
) -> tuple[ConflictItem, ...]:
    """Find deterministic same-section date-overlap conflicts.

    [PROVISIONAL] Signature matches draft `CORE_INTERFACE_CONTRACT.md` §D.3.
    """
    if section_id <= 0:
        raise ValueError(f"section_id must be positive, got {section_id}")
    if target_work_id is not None and target_work_id <= 0:
        raise ValueError(f"target_work_id must be positive, got {target_work_id}")

    seen_work_ids: set[int] = set()
    active_occupancies: list[tuple[WorkSnapshot, DateRange]] = []

    for work in works:
        if work.work_id is None:
            raise ValueError("Unsaved work (work_id is None) is not allowed in find_conflicts")
        if work.work_id <= 0:
            raise ValueError(f"work_id must be positive, got {work.work_id}")
        if work.work_id in seen_work_ids:
            raise ValueError(f"Duplicate work_id in works: {work.work_id}")
        seen_work_ids.add(work.work_id)

        if work.section_id != section_id:
            raise ValueError(
                f"Work {work.work_id} belongs to section {work.section_id}, expected {section_id}"
            )

        occupancy = physical_occupancy(work, today=today)
        if occupancy is None:
            continue
        active_occupancies.append((work, occupancy))

    # Sort by (start_date, end_date, work_id) for sweep-line pruning and determinism.
    active_occupancies.sort(
        key=lambda item: (item[1].start_date, item[1].end_date, item[0].work_id or 0)
    )

    conflicts: list[ConflictItem] = []
    count = len(active_occupancies)
    for idx in range(count):
        work_i, occ_i = active_occupancies[idx]
        assert work_i.work_id is not None
        for jdx in range(idx + 1, count):
            work_j, occ_j = active_occupancies[jdx]
            assert work_j.work_id is not None
            # `ranges_overlap` uses inclusive DateRange semantics, so the
            # sweep can stop only once the next start is strictly past this
            # interval's end. A shared boundary date still overlaps.
            if occ_j.start_date > occ_i.end_date:
                break
            if not ranges_overlap(
                occ_i.start_date,
                occ_i.end_date,
                occ_j.start_date,
                occ_j.end_date,
            ):
                continue

            need_code = _classify_clash_pair(work_i.status, work_j.status)
            if need_code is None:
                continue

            if target_work_id is not None and target_work_id not in (
                work_i.work_id,
                work_j.work_id,
            ):
                continue

            if work_i.work_id < work_j.work_id:
                first_w, second_w = work_i, work_j
            else:
                first_w, second_w = work_j, work_i
            assert first_w.work_id is not None and second_w.work_id is not None

            overlap_range = DateRange(
                start_date=max(occ_i.start_date, occ_j.start_date),
                end_date=min(occ_i.end_date, occ_j.end_date),
            )
            conflicts.append(
                ConflictItem(
                    section_id=section_id,
                    work_a_id=first_w.work_id,
                    work_b_id=second_w.work_id,
                    work_a_status=first_w.status,
                    work_b_status=second_w.status,
                    overlap_range=overlap_range,
                    need_code=need_code,
                )
            )

    conflicts.sort(
        key=lambda c: (
            c.overlap_range.start_date,
            c.overlap_range.end_date,
            c.work_a_id,
            c.work_b_id,
        )
    )
    return tuple(conflicts)
