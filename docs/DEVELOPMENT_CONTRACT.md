# RoadSync — Phase 3 Development Contract

This contract defines the authoritative Phase 3 development boundaries, conventions, and team ownership for RoadSync.

**Higher-level authority:** [RoadSync Frozen Technology Baseline v1.0](RoadSync_Baseline_v1.0_FROZEN.md) governs the frozen technology stack, API response/error envelope, migration order, `on_delete=PROTECT`, NULL-safe `CHECK` constraints, and reversible trigger `RunSQL` requirements. The `today` parameter convention and `Asia/Kolkata` timezone are governed by the approved Technology and Architecture Baseline (doc 03). Do not contradict or duplicate them here. *(Note: Python `3.14.11` and `accounts.Department` are explicit, documented additions/deviations recorded in [ENVIRONMENT_SETUP.md](ENVIRONMENT_SETUP.md) and [README.md](README.md).)*

---

## 1. Nine-App Architecture & Module Responsibilities

RoadSync uses a single Django project package (`config/`) and **nine root-level Django apps** (no `apps/` parent directory; `django.contrib.admin` is excluded):

| App | Responsibility |
|---|---|
| `accounts` | Custom `User` (`AUTH_USER_MODEL = "accounts.User"`), `Department`, `RoadSyncAuthBackend`, role/department permissions, and admin bootstrap/recovery commands. |
| `audit` | Audit actor context (`app.actor`), shared `AuditTestCaseMixin`, and upcoming `audit_log` / PostgreSQL trigger infrastructure. |
| `roads` | Road, section, work-type and configuration-version data (including the `occupancy_version` and `last_resurfaced_date` columns). |
| `works` | Work requests, lifecycle state transitions, extensions, and `Work.department` → `accounts.Department` references. |
| `coordination` | Clash detection orchestration, sequential scheduling, planner, and approval workflows. |
| `notifications` | Service-level notification delivery via `notifications.notify`. |
| `complaints_public` | Public road-work information and citizen complaint submissions. |
| `protection` | Resurfacing protection rules and enforcement. |
| `reports` | Reporting and visualizations (NumPy / Matplotlib). |

- **Feature templates & static assets:** Each feature app places its templates in `<app>/templates/<app>/` and static assets in `<app>/static/<app>/` (extending the shared base layouts/helpers in root `templates/` and `static/`).

---

## 2. Import Boundaries, Dependency Direction & `core/`

- **Approved dependency direction:**
  `accounts <- roads <- works <- coordination <- notifications and complaints_public`
  Dependencies flow strictly downward (leftward in the chain above). `audit` is the lowest layer: its non-test code imports no app package (test-only imports from `accounts.tests.factories` in `audit/tests.py` are allowed).
- **Pending placement/dependency rules:** Placement and dependency rules for `protection` and `reports` are not yet defined and remain pending confirmation.
- **`core/` rules:** All business logic in `core/` (`lifecycle.py`, `sequencing.py`, `clashes.py`, `planner.py`, `protection.py`, and deferred Tier 2 `emergency_priority.py`) must remain pure Python.
- **Forbidden imports in `core/`:** `django`, `psycopg`, `config`, and all nine Django apps. Enforced automatically by `tests/core/test_no_django.py` (`node.level == 0`, so relative imports within `core/` remain allowed).
- **Cross-app notification rule:** `works` and `coordination` must avoid circular imports when calling `notifications.notify`—use lazy imports inside service functions or dependency injection.

---

## 3. Custom User Model, Roles & Permission Conventions

- **`AUTH_USER_MODEL`:** `"accounts.User"` (extending `AbstractUser`, username-based auth, `Lower("username")` unique constraint, optional non-unique email, `is_staff=False` and `is_superuser=False` on all RoadSync accounts).
- **Roles (`User.Role`):** `ADMIN`, `DEPARTMENT`, `CITIZEN` (default `CITIZEN`, NOT NULL). Role is the sole source of RoadSync authority—do not use Django Groups, `is_staff`, or `is_superuser` for authorization.
- **User–Department constraint (`ck_user_role_department`):** `DEPARTMENT` requires a non-NULL `department` (`on_delete=PROTECT`); `ADMIN` and `CITIZEN` require `department IS NULL`.
- **Account creation (application-level convention):** Manager restrictions are application-level conventions, not database-enforced invariants. `User.objects.create_user()` accepts only `CITIZEN` and `DEPARTMENT`, while `ADMIN` accounts are created via `User.objects.create_admin()`, `bootstrap_admin`, or `recover_admin` (`create_superuser()` raises `NotImplementedError`). Teammates must **not** create users with `User.objects.create()` or `User(...).save()`, or assign `role` directly—always use the approved manager API.
- **Authentication:** `RoadSyncAuthBackend` rejects login and invalidates existing sessions on the next request when a `DEPARTMENT` user's `Department.is_active` is `False`.
- **Shared permissions API (`accounts/permissions.py`):** Feature modules must use:
  - `is_admin(user) -> bool`
  - `is_department_user(user) -> bool`
  - `is_citizen(user) -> bool`
  - `belongs_to_department(user, department_or_id) -> bool`
  - `can_access_department_data(user, department_id) -> bool`
  - All permission helpers return `False` for anonymous or inactive users. `belongs_to_department()` returns `False` for `ADMIN` users; use `can_access_department_data()` when checking admin-or-own-department access.

---

## 4. Audit Actor API & Audited-Write Conventions

- **PostgreSQL GUC:** `app.actor` (bound transaction-locally via `set_config('app.actor', actor, true)`).
- **Public API (`audit`):**
  - Builders: `audit.Actor.user(user_or_id)` (`user:<id>`, positive signed `bigint`: `1 <= id <= 9223372036854775807`), `audit.Actor.system(name)` (`system:<name>`), `audit.Actor.anonymous()` (`public:anonymous`).
  - Context / setter: `audit.audited(actor)` (preferred; captures any outer PostgreSQL `app.actor` via `_NOT_CAPTURED` sentinel before opening `transaction.atomic()`, and restores the captured DB value or `""` on exit without `ContextVar` fallback) and `audit.set_actor(actor)` (database-only; requires PostgreSQL `transaction.atomic()`, rejects rollback-marked connections and `ContextVar` mismatches, and does not mutate `ContextVar`).
- **Fail-closed status & future triggers:** Invalid actor strings and out-of-range `user:<id>` values are rejected by `audited()` and `set_actor()` today. Database-level fail-closed enforcement will arrive with the audit triggers (treating `NULL` and `""` as missing, validating complete format and `bigint` range before casts, and excluding `accounts_user.password` / `last_login` with no-op `UPDATE` skipping before actor enforcement). Until triggers are installed, writes without an actor are not blocked at the database level.
- **Planned trigger coverage:** `accounts_department` (creation, updates/renaming, deactivation/reactivation) and domain tables; `accounts_user.password` and `accounts_user.last_login` remain excluded.

---

## 5. Migration Ownership, Dependencies & Foreign-Key Conventions

- Each app owns its own `<app>/migrations/` package and must not modify another app's existing migrations (including `accounts.0001_initial`).
- User foreign keys must reference `settings.AUTH_USER_MODEL` (`from django.conf import settings`).
- `works.Work.department` will reference `accounts.Department` (explicit addition to the frozen baseline).
- Cross-app migrations must declare explicit `dependencies` on the target app migrations they reference.
- Follow the frozen baseline ([RoadSync_Baseline_v1.0_FROZEN.md](RoadSync_Baseline_v1.0_FROZEN.md)) for migration order, `on_delete=PROTECT`, NULL-safe `CHECK` constraints, and reversible trigger `RunSQL`.

---

## 6. Shared Files Reserved for Bhavya

To prevent merge conflicts and lock-file drift, the following shared files are maintained by **Bhavya** (coordinate before requesting changes):
- `config/settings.py`, `config/urls.py` (Bhavya adds each feature app's `include()` line when requested), `config/wsgi.py`, `config/asgi.py`, `manage.py`
- `requirements.txt`, `requirements.lock.txt` (do not independently regenerate `requirements.lock.txt`)
- `.env.example`, `.gitignore`, `.github/pull_request_template.md`
- Root `templates/` and `static/` shared base layouts/helpers
- `accounts/` foundation and `audit/` infrastructure

---

## 7. Testing Conventions

- **Core unit tests (pure Python, no Django/DB):**
  - macOS: `.venv/bin/python -m unittest discover -v -s tests/core -t .`
  - Windows: `.venv\Scripts\python.exe -m unittest discover -v -s tests/core -t .`
- **Django / PostgreSQL 16 tests:**
  - macOS: `.venv/bin/python manage.py test`
  - Windows: `.venv\Scripts\python.exe manage.py test`
- **`AuditTestCaseMixin` (`audit/testing.py`) limitation:** Currently supports **`TestCase` only** (not `TransactionTestCase`) because `setUp()` holds an `audited()` `transaction.atomic()` block open until `addCleanup()`.
  - `TransactionTestCase` tests without `AuditTestCaseMixin` must clear `audit_log` themselves and wrap individual operations in `audit.audited()` as needed.
  - Shared test factories in `accounts/tests/factories.py` bind `Actor.system("test_factory")` around their writes (safe in `TestCase`, `TransactionTestCase`, and `setUpTestData`).
  - Direct non-factory writes performed in `setUpTestData` occur **before** `AuditTestCaseMixin.setUp()` binds an actor and must explicitly use `audit.audited()`.
  - Custom `setUp()` methods in subclasses using `AuditTestCaseMixin` must call `super().setUp()` first.
- Expected failing DB constraint checks inside `TestCase` must each be wrapped in their own `with transaction.atomic():` block so an `IntegrityError` does not poison the outer test transaction.

---

## 8. Git Branches, Synchronization & Focused PR Workflow

- **Permanent branches:** `main` (PR-only by team policy), `dev/bhavya`, `dev/hetav`, `dev/hetvi`.
- **Syncing:** Fetch `origin` and merge `origin/main` into your `dev/<name>` branch (`git merge origin/main`)—never rebase shared branches or force-push.
- **PRs & merging:** Open small, focused PRs from `dev/<name>` targeting `main` using `.github/pull_request_template.md`. Bhavya performs final integration review and merges approved PRs.
- **Hygiene:** Never commit `.env`, `.venv/`, `media/`, `staticfiles/`, or real credentials. Run `git diff --check` before committing.

---

## 9. Team Module Ownership

| Member | Owned Modules & Responsibilities |
|---|---|
| **Bhavya** | `accounts`, `roads`, `works` (work requests), `core/lifecycle.py`, `core/sequencing.py`, `audit` infrastructure, shared `config/`/`templates/`/`static/`, lock file, and final integration review/merges. |
| **Hetav** | Clash detection (`core/clashes.py`), planner (`core/planner.py`), `coordination`, `lock_sections` and `bump_section_version`, admin work review, emergency confirmation, coordination screens, and approval workflows. |
| **Hetvi** | Resurfacing protection (`core/protection.py`, `protection`), `complaints_public`, `reports`, `notifications`, and seed loader/demo data (seed-loader writes must use a `system:<name>` audit actor). |

### Cross-Owner Interface: `resurfacing.on_work_completed`
- Hetvi's `resurfacing.on_work_completed` writes `roads_roadsection.last_resurfaced_date` inside the completion transaction.
- Ownership of the `roads` models and `roads` migrations remains with Bhavya; Hetvi must not edit Bhavya's `roads` models or migrations.

### Interfaces Pending Confirmation in Upcoming PRs
The following interfaces are not yet implemented in code and must be confirmed before cross-module integration:
- Exact module location and signature of `lock_sections` and `bump_section_version` (owned by Hetav; must be importable by `works` without an upward dependency, must also serve `config.apply_change`, while preserving Bhavya's ownership of the `roads` model and migrations).
- Exact `last_resurfaced_date` write path for `resurfacing.on_work_completed`.
- Exact placement and dependency rules for `protection` and `reports`.
- Exact signature and payload contract of `notifications.notify(...)`.
- Exact `audit_log` table schema, migration (`audit.0001` / `accounts.0002_audit_triggers`), and PostgreSQL trigger SQL.
- Exact model field names and service signatures in `roads`, `works`, `coordination`, `protection`, `complaints_public`, and `reports`.
