# tests/

Shared test root for RoadSync.

**Owner:** All members (each member owns tests for their modules)

## Structure
- `tests/core/` — Pure Python unit tests for `core/` (no Django or PostgreSQL required).
- `<app>/tests/` — Django application-level tests (created with the app skeletons in the next stage).
- `tests/integration/` — PostgreSQL integration, cross-module, and concurrency/transaction tests.
