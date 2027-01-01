# RoadSync Works Milestone 2 — Integration Checklist

**Status:** Pending External PR Dependencies (`locking.py`, `coordination`, Protection PR #14)

## 1. Locking Integration (Hetav — Blocks Final `complete_work` Sign-off)
- **Dependency:** `locking.py` (`lock_sections`, `bump_section_version`) must be merged into `main`.
- **Required change in `works/services.py` (`complete_work`):**
  1. Acquire `ConfigVersion` `FOR SHARE` and affected `RoadSection` row locks in ascending ID order at the start of the `complete_work` transaction via `lock_sections([work.section_id])`.
  2. Delegate `RoadSection.occupancy_version` increment to `locking.bump_section_version(work.section_id)`.
  3. Add PostgreSQL concurrency tests verifying lock order (`ConfigVersion` then `RoadSection`) and `LOCK_CONFLICT` (`55P03` / `40P01`) under real concurrent transactions.

## 2. Coordination Integration (Hetav)
- **Dependency:** `coordination` app models/services merged into `main`.
- **`edit_work`:** When a `PENDING` work is edited, supersede any affected `PROPOSED` coordination plan referencing that work. If `edit_work` changes `work.section_id`, supersede/re-evaluate affected `PROPOSED` plans for **both** the old section and the new section.
- **`withdraw_work`:** When a `PENDING` work is withdrawn (`WITHDRAWN_PENDING`), supersede any affected `PROPOSED` coordination plan referencing that work.

## 3. Protection Integration (Hetvi — Protection PR #14)
- **Dependency:** Protection PR #14 corrected, reviewed, and merged into `main`.
- **`complete_work`:** Inside the `complete_work` transaction (after `Work` transitions to `COMPLETED` and `section.occupancy_version` bumps), call `resurfacing.on_work_completed(work)` so `roads_roadsection.last_resurfaced_date` is updated when `work.work_type.resurfaces` is `True`.
