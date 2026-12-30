# RoadSync — Audit Architecture & Actor Convention

This document records the audit-actor convention, shared test infrastructure, and planned PostgreSQL trigger coverage for RoadSync. *(Audit triggers themselves are deferred to the dedicated audit migration.)*

---

## 1. Audit Actor Convention (`audit.context`)

All audited database writes must bind a non-empty actor string via `audit.context.audit_actor(actor)`:

- **Authenticated user actions:** `user:<user_id>` (via `user_actor(user)`)
- **Initial admin bootstrap:** `system:bootstrap_admin` (`ACTOR_BOOTSTRAP_ADMIN`)
- **Admin recovery:** `system:recover_admin` (`ACTOR_RECOVER_ADMIN`)
- **Anonymous public actions:** `public:anonymous` (`ACTOR_PUBLIC_ANONYMOUS`)
- **Automated system operations:** `system:<operation>` (via `system_actor(operation)`)

### PostgreSQL Integration & Fail-Closed Behaviour
- Inside a Django `transaction.atomic()` block on PostgreSQL, `audit_actor()` sets the transaction-local GUC `roadsync.audit_actor` via `SELECT set_config('roadsync.audit_actor', <actor>, true)`.
- Planned PostgreSQL audit triggers will read `current_setting('roadsync.audit_actor', true)` and fail closed if the actor is missing or empty.
- Python service code can enforce the same fail-closed contract with `require_audit_actor()`, which raises `AuditActorMissingError` when no actor is bound.

---

## 2. Shared Test Infrastructure (`audit.testing`)

Future app and integration tests should inherit `audit.testing.AuditTestCaseMixin`:
- Automatically binds `default_audit_actor` (`"system:test"`) in `setUp()` and resets it via `addCleanup()` so actor context never leaks across tests.
- Provides `truncate_audit_logs()` using `DELETE` inside `TestCase` savepoint transactions and `TRUNCATE TABLE audit_log RESTART IDENTITY CASCADE` outside atomic blocks.

---

## 3. Planned Audit-Trigger Table Coverage

In addition to `accounts_user` and core domain tables, the future PostgreSQL audit-trigger design explicitly covers **`accounts_department`**:
- **Covered operations on `accounts_department`:** creation (`INSERT`), updates and renaming (`UPDATE` of `name` / `code`), and deactivation/reactivation (`UPDATE` of `is_active`).
- **Excluded sensitive/noisy columns on `accounts_user`:** `password` and `last_login` must remain excluded from audit logging.
