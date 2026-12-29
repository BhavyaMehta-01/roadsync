# tests/integration/

PostgreSQL integration, cross-module, and concurrency/transaction tests.

**Owner:** All members (coordinated by Member 1)

## Purpose
Holds gate tests and cross-app tests requiring PostgreSQL 16 (including NULL-safe CHECK constraints, trigger-based `audit_log` checks, `config_version` vs. section locking concurrency tests, and `approve_plan` Class A/B/C transaction tests).
