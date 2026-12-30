# RoadSync — Audit Architecture & Actor Convention

This document records the audit-actor contract, transaction lifecycle, shared advisory locking, and planned PostgreSQL trigger coverage for RoadSync. *(Audit triggers themselves are deferred to the dedicated audit migration.)*

---

## 1. Audit Actor Contract (`audit`)

### Public API & PostgreSQL GUC
- **PostgreSQL GUC:** `app.actor`
- **Actor builders:**
  - `audit.Actor.user(user_or_id)` → `user:<integer>` (positive integer ID)
  - `audit.Actor.system(name)` → `system:<non-empty-name>` (matching `[A-Za-z0-9._-]+`)
  - `audit.Actor.anonymous()` → `public:anonymous`
- **Public functions:**
  - `audit.audited(actor)` — context manager that validates `actor`, opens `transaction.atomic()`, binds `app.actor` transaction-locally (`set_config('app.actor', actor, true)`), and binds the Python `ContextVar`.
  - `audit.set_actor(actor)` — validates `actor` and binds `app.actor` inside an already-open `transaction.atomic()`.

### Transaction Lifecycle & Fail-Closed Behaviour
- `audit.audited()` opens `transaction.atomic()` **before** setting `app.actor`, so calling it outside an existing transaction, inside an outer `transaction.atomic()`, or before a service opens its own `transaction.atomic()` preserves `app.actor` across the transaction.
- On exit, `finally` restores the previous Python `ContextVar`. If an outer `audited()` context is active and the transaction is healthy, `app.actor` is restored to the outer actor; when the outermost `audited()` exits, `app.actor` is **not** routinely reset to an empty string (`SET LOCAL` expires naturally when the transaction ends).
- Invalid or missing actors fail closed (`ValueError` / `AuditActorMissingError`). Planned PostgreSQL triggers will read `current_setting('app.actor', true)` and fail closed when missing.

---

## 2. Shared Test Infrastructure (`audit.testing`)

`audit.testing.AuditTestCaseMixin` currently supports **`TestCase` only** (it is not compatible with `TransactionTestCase` because `setUp()` holds an `audited()` `transaction.atomic()` block open until `addCleanup()`, which interferes with `TransactionTestCase` commit/concurrency semantics):
- Automatically clears `audit_log` during `setUp()` via `DELETE FROM audit_log` (no `TRUNCATE ... CASCADE`), safely no-oping if `audit_log` does not yet exist.
- Binds `default_audit_actor` (`system:test`) and guarantees cleanup via `addCleanup()` even when exceptions occur.

---

## 3. Admin Creation & Recovery Concurrency (`accounts.services`)

- Both `bootstrap_admin_user()` and `recover_admin_user()` acquire a shared PostgreSQL transaction-level advisory lock (`acquire_admin_advisory_lock()`) using a fixed 64-bit bigint key (`ADMIN_ADVISORY_LOCK_KEY = 726384910274819203`) inside `transaction.atomic()`.
- Unsupported database vendors are explicitly rejected rather than silently skipping locking.
- Each call sets `SET LOCAL lock_timeout = '5s'` and enforces a 5-second lock acquisition deadline, raising `OperationalError` (caught and surfaced as `CommandError` by the management commands) and rolling back cleanly on timeout.
- **Isolation assumption:** PostgreSQL's default `READ COMMITTED` isolation level is assumed; acquiring the shared advisory lock before checking existing `ADMIN` rows serializes concurrent `bootstrap_admin` and `recover_admin` calls so each transaction observes committed changes from the preceding holder.

---

## 4. Planned Audit-Trigger Table Coverage

- **`accounts_department`:** Explicitly covered for creation (`INSERT`), updates and renaming (`UPDATE` of `name` / `code`), and deactivation/reactivation (`UPDATE` of `is_active`).
- **Excluded columns on `accounts_user`:** `password` and `last_login` remain excluded from audit logging.
- **Future `DELETE` & no-op `UPDATE` handling:** Planned triggers will record `DELETE` operations with `OLD` row state and skip no-op `UPDATE`s where tracked columns do not change (including updates touching only excluded columns such as `last_login`).
