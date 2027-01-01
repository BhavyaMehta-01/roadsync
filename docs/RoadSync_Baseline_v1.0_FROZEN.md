# RoadSync Requirements and Interface Baseline v1.0 (FROZEN)

Status: FROZEN. Changes only through an explicit, recorded change request approved by the project lead.
Scope: consolidates the three approved documents plus decisions S1-S7 and the three accepted corrections (pins, config_version locking, approval failure semantics).
Source-of-truth order if anything conflicts: (1) the three approved documents (Requirements, Team Distribution, Technology Baseline), (2) this baseline, (3) everything else. Tier 1/2/3 feature lists and the out-of-scope list are exactly as in the Requirements document and are not repeated here.

---

## 0. Revision history

| Version | Change |
|---|---|
| v1.0 | Merged consolidated baseline; includes S1-S7, exact dependency pins, config_version lock verification, approval failure transaction semantics, NULL-safe CHECK constraints (W7-W9). FROZEN. |

---

## 1. Identity and boundaries

- Project: RoadSync, a smart road-work coordination and clash-prevention platform. College prototype: about 10 sample roads, 3 departments (Water, Electricity, Roads; names live in data, not code). Not a production government system.
- One road section is the atomic unit for clash detection, protection, history and coordination. One work request = one section.
- No ML training. No libraries or infrastructure beyond the approved stack.
- Tier 2 starts only after Tier 1 passes its gate tests. Full-closure adjacency demo is Tier 2 conditional; closure-level data stays Tier 1 (S5).

## 2. Technology baseline (exact pins)

| Component | Pin |
|---|---|
| Python | 3.13.18 |
| Django | 6.1.4 |
| psycopg | psycopg[binary] 3.3.11 (psycopg-binary 3.3.11) |
| PostgreSQL | 16.16 (all three machines: major 16) |
| NumPy | 2.6.0 |
| Matplotlib | 3.11.2 |
| Pillow | 13.0.0 (Tier 2 images only) |
| Transitive | asgiref 3.14.0, sqlparse 0.6.1, tzdata 2026.6 |

- `requirements.txt`: Django, psycopg[binary], numpy, matplotlib (exact pins). `requirements.lock.txt`: full `pip freeze`.
- Frontend: HTML5, CSS3, Bootstrap 5, vanilla JS ES6, Fetch API. Tier 2 map: Leaflet + OpenStreetMap.
- Database: PostgreSQL only. Hybrid: Django ORM for auth/users/roles/infrastructure, explicit SQL for important domain operations. Django migrations own the schema; triggers and special constraints go through `RunSQL`.
- Verification limits: pins were verified by install and tests on Linux over a Unix socket. macOS and Windows were not tested; first local setup must re-run the smoke checks. Django 6.1 supports Python 3.12 to 3.15; PostgreSQL 14 support was dropped for 6.1.
- Settings pins: `DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"`, `AUTH_USER_MODEL = "accounts.User"`, `ATOMIC_REQUESTS = False`. `django.contrib.admin` is not installed; `manage.py bootstrap_admin` replaces `createsuperuser`.
- Isolation level stays READ COMMITTED (asserted). `lock_timeout` default 5s.

## 3. Roles and ownership

| Member | Ownership |
|---|---|
| Member 1 (project lead) | Auth, roles, department verification, roads/sections, work types, settings, department work requests and lifecycle, audit and actor identity, sequencing rules and cycle detection, Tier 2 neighbouring-road warnings, shared structure, ER diagram, final PR review and integration. |
| Member 2 (Hetav) | Clash detection, sequential scheduling and planner, coordination plan lifecycle and versioning, coordination screens, safe approval and overrides, section locking and version helper, admin work review, emergency confirmation, Tier 2 emergency priority. |
| Member 3 (Hetvi) | Resurfacing protection and last-resurfaced date, complaints and tracking, public information, excavation history, reports and charts, notifications, demo scenarios and seed loader, Tier 2 complaint grouping/images/public map. |

Each member owns frontend, backend, database implementation and tests for their functionality.

## 4. Work lifecycle and validations

States: `PENDING`, `APPROVED`, `ONGOING`, `COMPLETED`, `REJECTED`, `CANCELLED`. "Delayed" is derived, never stored.

- Dates are inclusive calendar days: `end = start + duration - 1`.
- Notice period: 7 days, Admin-configurable (`min_notice_days`), checked at submission.
- Short-notice non-emergency submission: stored as a `REJECTED` Work (`rejection_source = SYSTEM`, `rejection_reason_code = INSUFFICIENT_NOTICE`), no notification (S3), HTTP 201 with `status: REJECTED`.
- Start date in the past: error `START_IN_PAST`, no record created (S2).
- Admin rejection requires a non-blank reason (S1).
- Cancellation kinds: `WITHDRAWN_PENDING` (department withdraws own Pending work) and `CANCELLED_APPROVED` (Admin-approved change request). Ongoing work cannot use ordinary cancellation.
- Approved dates are write-once. Approved work is never edited directly; use cancellation and resubmission or the approved change-request process. Never automatically move approved work.
- Revised end dates are extension-only, validated against `COALESCE(revised_end, approved_end)` inside a guarded UPDATE. Outdated extension returns `NOT_AN_EXTENSION`.
- Overdue ongoing work keeps occupying its section until completion is recorded.
- Requested, approved, revised and actual dates are all preserved.
- Start validation codes: `START_BEFORE_APPROVED`, `START_IN_FUTURE`, `START_AFTER_APPROVED_END`, `NOT_APPROVED`. DB CHECK also enforces `actual_start >= approved_start`.
- Completion validation codes: `END_BEFORE_START`, `END_IN_FUTURE`, `NOT_ONGOING`.
- `last_resurfaced_date` is updated only when the completed work type has `resurfaces = true`, inside the completion transaction (`resurfacing.on_work_completed`).

## 5. Clash, protection and coordination

- Clash detection and resurfacing protection are symmetric (excavation vs resurfacing both ways). Protection years: `resurfacing_protection_years = 2`, configurable.
- Clash detection is rechecked immediately before approval, inside the lock.
- Coordination needs: `DATE_CLASH_PENDING`, `DATE_CLASH_APPROVED`, `SEQUENCE_ORDER_VIOLATION`.
- Plans are strictly sequential, one per section, covering all pending works in the need.
- Auto-generation produces only a `PROPOSED` or `INFEASIBLE` plan. It never approves work, never moves approved work. Department responses and Admin approval remain mandatory.
- Response deadline: `plan_response_deadline_days = 3`. The only exception to mandatory responses is "proceed after deadline with recorded reason", stored as an `admin_override` of kind `PLAN_PROCEED`.
- Editing or withdrawing a pending work that is in a plan supersedes the plan.
- Plan reason codes: `WORK_APPROVED`, `WORK_CANCELLED`, `WORK_COMPLETED`, `END_REVISED`, `EMERGENCY_OVERRIDE`, `INPUT_CHANGED`, `CONFIG_CHANGED`, `RECHECK_FAILED`, `START_PASSED`, `NO_LONGER_NEEDED`, `RULE_CYCLE`.
- A plan records `section_version_at_generation` and `config_version_at_generation`.

## 6. Locking, versioning and configuration

- One lock order for every operation: (1) the single `config_version` row, `FOR SHARE` for every `lock_sections` caller and `FOR UPDATE` for configuration changes; (2) section rows in ascending id order. All locks are acquired up front.
- `work.version` bumps on every Work write. `section.occupancy_version` bumps only on: approve, cancel approved, complete, revised end approved, emergency override. `config_version` bumps on changes to `resurfacing_protection_years`, `demo_date_override`, work types and sequencing rules.
- Configuration values are read only after `lock_sections`; no in-process caching.
- `config.apply_change` never calls `lock_sections` and never touches section, Work or plan rows (verified: upgrading SHARE to UPDATE in two transactions deadlocks, SQLSTATE 40P01).
- Isolation level asserted READ COMMITTED (REPEATABLE READ failed with 40001 in testing).
- `FOR UPDATE` / `FOR SHARE` appear only in `locking.py`.
- Lock timeout or deadlock maps to HTTP 409 `LOCK_CONFLICT`.
- Liveness note (not a correctness issue): a config change can be overtaken by new shared requests. Guarantee covers only writers using `apply_change`.
- Verified on PostgreSQL 16.16: config change blocks until an open approval commits; approval started during a config change reads the new version; 480 approvals plus 120 config changes produced 0 deadlocks and 0 version changes inside an approval.

## 7. Approval transaction semantics (`approve_plan`)

`approve_plan` is a top-level transaction. It asserts it is not already inside an atomic block. `ATOMIC_REQUESTS` stays off. `approve_work` and `approve_plan` share a private `_commit_approvals`.

Check order: eligibility, then plan validity (which may mark Stale), then client expectations.

| Class | Meaning | Outcome |
|---|---|---|
| A: precondition errors | `PERMISSION_DENIED`, `PLAN_NOT_FOUND`, `PLAN_NOT_APPROVABLE`, `expected_plan_id` mismatch, `STALE_VERSION` (client expectation vs a still-valid plan) | Raised. Nothing written. |
| B: plan staleness | Plan found invalid at validity check | Returned as `ApprovalResult(ok=False, code=STALE_PLAN, reason)`. Only the Stale plan update and the `PLAN_UPDATED` notification commit. HTTP 409. |
| C: unexpected failure | Database error, lock timeout, deadlock, guarded UPDATE rowcount other than 1, hook failure | Propagates. Entire transaction rolls back. |

Never swallow a database error inside the transaction (it poisons the transaction; verified). Never raise for class B, since raising would lose the Stale marking.

## 8. Audit and actor identity

- PostgreSQL triggers write `audit_log`. Actor is the transaction-local variable `app.actor`: `user:<bigint>`, `system:<name>` or `public:anonymous`.
- Trigger is fail-closed: raises on missing or invalid actor; skips no-op updates and excluded columns (`password`, `last_login`).
- `audit_log.actor_user_id` is `bigint` with no foreign key (avoids a circular migration dependency; matches the BigAutoField user PK, verified).
- Every audited operation gets an actor via `Actor.user/system/anonymous` and `audit.set_actor` / `audit.audited`. No routine UNSET. Bootstrap and system operations use `system:<name>`.
- Test base class must `TRUNCATE audit_log` in setUp (it is not a Django model, so test flush does not clear it).

## 9. Emergency handling

- Fields set together: `emergency_requested`, `emergency_requested_at` (server time), `emergency_reason`.
- Editable only while Pending and unconfirmed; frozen once confirmed (S4). Switching off clears both fields; history stays recoverable from the audit log.
- Confirmation does not auto-approve and does not bypass every conflict rule.
- `emergency_impact` is its own table (several emergencies can affect one work).
- Override requires a reason and an `admin_override` record; affected approved work is flagged, never moved.
- Tier 1 and Tier 2 notification scopes stay separate.

## 10. Data contract

### 10.1 Tables
`accounts_user` (custom user), `roads_road`/`roads_roadsection` (adds `occupancy_version`, `last_resurfaced_date`), `roads_worktype`, `roads_configversion` (seed row), `works_work`, `works_workchangerequest`, `coordination_coordinationplan`, `planitem`, `planresponse`, `adminoverride`, `emergencyimpact`, `notifications_notification`, `audit_log`. Foreign keys all `ON DELETE PROTECT`.

### 10.2 `works_work` fields
`id bigint`, `department_id`, `section_id`, `work_type_id`, `created_by`, `status`, `closure_level (NONE|PARTIAL|FULL)`, `description`, `internal_notes`, `submitted_at`, `short_notice`, `requested_start/end`, `approved_start/end`, `revised_end`, `actual_start/end`, `cancellation_kind`, `cancelled_at/by`, `cancellation_reason`, `rejected_at/by`, `rejection_source`, `rejection_reason_code`, `rejection_reason`, `emergency_requested`, `emergency_requested_at`, `emergency_reason`, `emergency_confirmed`, `emergency_confirmed_by`, `emergency_confirmed_at`, `version`.

### 10.3 CHECK constraints (all NULL-safe; each needs a "must reject" test including NULL inputs)
- W1 date order (requested, approved, actual).
- W2 approved dates by status and cancellation kind.
- W3 actual dates by status, plus `actual_start >= approved_start` and `actual_start <= COALESCE(revised_end, approved_end)`.
- W4 `revised_end > approved_end`.
- W5 cancellation fields consistent with `cancellation_kind`.
- W6 rejection fields consistent with `rejection_source`.
- W10 `ck_short_notice_approval_needs_confirmation`: `NOT short_notice OR approved_start IS NULL OR emergency_confirmed`.

```sql
-- W7 ck_emergency_request_fields
(emergency_requested AND emergency_requested_at IS NOT NULL
   AND COALESCE(btrim(emergency_reason), '') <> '')
OR (NOT emergency_requested AND emergency_requested_at IS NULL AND emergency_reason IS NULL)

-- W8 ck_emergency_confirm_fields
(emergency_confirmed AND emergency_requested AND emergency_confirmed_at IS NOT NULL
   AND emergency_confirmed_by IS NOT NULL
   AND COALESCE(emergency_confirmed_at >= emergency_requested_at, false))
OR (NOT emergency_confirmed AND emergency_confirmed_at IS NULL AND emergency_confirmed_by IS NULL)

-- W9 ck_short_notice_requires_emergency
NOT short_notice OR emergency_requested
  OR (status = 'REJECTED' AND rejection_reason_code IS NOT DISTINCT FROM 'INSUFFICIENT_NOTICE')
```

### 10.4 Settings keys
`min_notice_days=7`, `resurfacing_protection_years=2`, `plan_response_deadline_days=3`, `demo_date_override`.

## 11. Code interface contract

Pure Python, Django-free `core/` package: `ranges_overlap`, `effective_end`, `has_short_notice`, `validate_submission`, `validate_start`, `validate_completion`, `validate_extension`, `find_conflicts`, `check_protection`, `evaluate_coordination_needs`, `generate_plan`, `detect_cycle`.

Services: `Actor.user/system/anonymous`, `audit.set_actor`, `audit.audited`, `locking.lock_sections`, `locking.bump_section_version`, `config.apply_change`, `works.*`, `coordination.approve_plan`, `coordination.approve_work`, `resurfacing.on_work_completed`, `notifications.notify`.

Tier 1 notification events: `WORK_APPROVED`, `WORK_REJECTED` (Admin rejections only), `CLASH_DETECTED`, `PLAN_PROPOSED`, `PLAN_UPDATED`.

API envelope: `{"ok": true, "data": ...}` or `{"ok": false, "error": {"code", "message", "fields"}}`. HTTP: 400 validation, 403 permission, 404 missing, 409 stale or lock conflict, 500 unexpected.

## 12. Database ownership and migration chain (S7)

- Owners: Member 1 = `audit`, `accounts`, `roads`, `works`. Hetav = `coordination`. Hetvi = `notifications`. Hetvi's `protection`, `complaints_public`, `reports` apps have no baseline tables.
- The custom user model exists before the first migration.
- Chain:
  - `audit.0001`, `audit.0002` (no dependencies)
  - `accounts.0001` (none), `accounts.0002_audit_triggers`
  - `roads.0001` (depends on `accounts.0001` as ordering anchor; includes `configversion` and its seed row), `roads.0002_audit_triggers`
  - `works.0001`, `works.0002_audit_triggers`
  - `coordination.0001`, `coordination.0002_audit_triggers`
  - `notifications.0001` (depends on `accounts.0001`, `works.0001`, `coordination.0001`)
  - `complaints_public.0001` later
- Dependency direction is strictly downward: accounts <- roads <- works <- coordination <- notifications and complaints_public.
- Merge order: audit, accounts, roads, works, coordination, notifications.

## 13. Implementation boundaries and gate tests

- No feature work before Phase 0 (repository, environment, shared skeleton) is complete and merged.
- Gate tests before Tier 1 sign-off: NULL-safe CHECK rejection tests; fail-closed actor test; no-op update writes no audit row; emergency history recoverable from audit; approval class A/B/C tests (B commits only Stale plus notification, C rolls back everything, swallowed DB error poisons transaction); config-versus-approval lock test; migrate from empty and unapply/reapply of `0002` migrations; `makemigrations --check` clean.
- S6: faculty confirmation query (Django, psycopg, graph algorithms, Leaflet) is sent by the project lead. Baseline setup may proceed while waiting; feature implementation waits for the answer or the lead's explicit acceptance of the risk.
- Workflow: `main` stable; long-lived member branches; focused PRs with implementation, tests, limitations and known issues; lead performs final review and merge; lead's own PRs get an additional peer or automated check; never merge to meet a deadline.

---

## 14. Additive Clarification / Errata — Decision D-06 (Approved 2027-01-01)

> **Additive Errata Note:** Original Baseline v1.0 content above is preserved unchanged. This clarification records the project-lead-approved resolution of `D-06` (referencing **Requirements §3 and §8**).

- **`roads_worktype` capability columns:** `roads.WorkType` (`roads_worktype`) carries two independent, non-nullable Boolean columns—`excavates` (`BooleanField(null=False)`) and `resurfaces` (`BooleanField(null=False)`)—with **no model default**. Every work-type record must explicitly classify both capabilities; all four combinations are valid, no database `CHECK` constraint is required, and neither flag may be inferred from the other, the name, or the code.
- **ORM-to-core mapping & backfill:** `WorkTypeInfo` in `core/contracts.py` already carries both fields; ORM-to-core mapping belongs in the Django `roads` layer (e.g., `roads/core_mapping.py`). No backfill migration is needed because `roads.WorkType` has no prior model or migration.
- **Capability immutability rule (approved future model/service requirement):** Once at least one work references a work type, its `excavates` and `resurfaces` flags cannot be changed (other work-type properties do not automatically become immutable). If capabilities must change, create a new work type with a new code. Enforcement must be implemented in the application/service layer (not merely by disabling fields in Django admin), and attempts to change these flags must be auditable.
