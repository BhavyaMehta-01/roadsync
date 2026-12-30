# RoadSync — Audit Architecture & Actor Convention

This document records the audit-actor contract, transaction lifecycle, shared advisory locking, and planned PostgreSQL trigger coverage for RoadSync. *(Audit triggers themselves are deferred to the dedicated audit migration.)*

---

## 1. Audit Actor Contract (`audit`)

### Public API & PostgreSQL GUC
- **PostgreSQL GUC:** `app.actor`
- **Actor builders:**
  - `audit.Actor.user(user_or_id)` → `user:<integer>` (positive signed 64-bit `bigint`: `1 <= id <= 9223372036854775807`)
  - `audit.Actor.system(name)` → `system:<non-empty-name>` (matching `[A-Za-z0-9._-]+`)
  - `audit.Actor.anonymous()` → `public:anonymous`
- **Public functions:**
  - `audit.audited(actor)` — context manager that validates `actor`, captures any prior PostgreSQL `app.actor` (`_NOT_CAPTURED` sentinel when skipped/outside), opens `transaction.atomic()`, binds `app.actor` transaction-locally (`set_config('app.actor', actor, true)`), and binds the Python `ContextVar`.
  - `audit.set_actor(actor)` — database-only helper that validates `actor` and binds `app.actor` inside an already-open PostgreSQL `transaction.atomic()` (not marked for rollback, and not overriding a different active `ContextVar` actor). Does **not** mutate the `ContextVar`; new application code should prefer `audit.audited()`.

### Transaction Lifecycle & Fail-Closed Behaviour
- `audit.audited()` opens `transaction.atomic()` **before** setting `app.actor`, so calling it outside an existing transaction, inside an outer `transaction.atomic()`, or before a service opens its own `transaction.atomic()` preserves `app.actor` across the transaction.
- On exit (`finally`, after the inner `transaction.atomic()` exits), `audited()` resets the `ContextVar`. If it was entered inside an outer `transaction.atomic()`, it restores the captured PostgreSQL `app.actor` value (never falling back to `ContextVar`), or sets `app.actor` to `""` when the captured value was `None` or `_NOT_CAPTURED`—preventing actor leaks to subsequent writes in the outer transaction. Outermost `audited()` exits require no extra restoration SQL.
- Invalid actor strings and out-of-range `user:<id>` values fail closed (`ValueError` / `AuditActorMissingError`). Planned PostgreSQL triggers will read `NULLIF(current_setting('app.actor', true), '')`, fail closed on `NULL` or `""`, validate complete actor format and `bigint` range before casting, and exclude `password` / `last_login` (skipping no-op `UPDATE`s before actor enforcement).

---

## 2. Shared Test Infrastructure (`audit.testing`)

`audit.testing.AuditTestCaseMixin` currently supports **`TestCase` only** (it is not compatible with `TransactionTestCase` because `setUp()` holds an `audited()` `transaction.atomic()` block open until `addCleanup()`):
- Automatically clears `audit_log` during `setUp()` via `DELETE FROM audit_log` (no `TRUNCATE ... CASCADE`), safely no-oping if `audit_log` does not yet exist.
- Binds `default_audit_actor` (`system:test`) and guarantees cleanup via `addCleanup()` even when exceptions occur.
- Custom `setUp()` methods in subclasses using `AuditTestCaseMixin` must call `super().setUp()` first.
- Test factories in `accounts/tests/factories.py` bind `Actor.system("test_factory")` directly around their writes (working in `TestCase`, `TransactionTestCase`, and `setUpTestData`). Direct non-factory writes in `setUpTestData` must explicitly use `audit.audited()`.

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
