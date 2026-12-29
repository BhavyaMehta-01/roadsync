# core/

Framework-independent, pure Python business logic for RoadSync.

## Rules
- Must NOT import Django (`django.*`), Django models, views, or database connections.
- Must remain testable with pure Python in `tests/core/` without Django or PostgreSQL.

## Planned Modules and Ownership
- `lifecycle.py` (Member 1): `effective_end`, `ranges_overlap`, `has_short_notice`, `validate_submission`, `validate_start`, `validate_completion`, `validate_extension`
- `sequencing.py` (Member 1): sequencing rules and `detect_cycle`
- `clashes.py` (Hetav): `find_conflicts` (clash detection)
- `planner.py` (Hetav): `evaluate_coordination_needs`, `generate_plan` (sequential scheduling and planner)
- `protection.py` (Hetvi): `check_protection` (resurfacing protection logic)

## Deferred (Tier 2)
- `emergency_priority.py` (Hetav): deferred until Tier 2 begins (after Tier 1 gate tests pass).
