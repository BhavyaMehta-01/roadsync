# docs/

Project documentation and architecture references for RoadSync.

**Owner:** Member 1 (shared with all members for their sections)

## Planned Contents
- Project structure and architecture overview (including the 9 fixed Django apps and Section 7 placement decisions)
- Technology stack and local setup guide
- Entity-Relationship (ER) diagram (Member 1)
- Team ownership and contribution guide
- [Frozen Technology Baseline v1.0](RoadSync_Baseline_v1.0_FROZEN.md)
- [Phase 3 Development Contract](DEVELOPMENT_CONTRACT.md)
- [Audit Architecture & Actor Convention](AUDIT_ARCHITECTURE.md)

## Architectural Decisions (Additions to Frozen Baseline)
- **Department model placement:** `Department` is implemented in the `accounts` app (`accounts.Department`), and `works.Work.department` will reference `accounts.Department`. This is an explicit addition to the previously frozen baseline, whose original table list did not include a department table.
