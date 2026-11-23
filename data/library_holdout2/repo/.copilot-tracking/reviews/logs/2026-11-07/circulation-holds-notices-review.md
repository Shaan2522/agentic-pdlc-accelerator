# Review: Sign-in, holds and member notices

## Executive Summary

* Task ID: HVE-TASK-032
* Assessment: Sign-in, holds and history purge conform; notices work in staging but have no automated tests.
* Why this matters: A regression in notices would go unnoticed until members complain.
* Review execution: Complete
* Assessed outcome: Residual work
* Review depth: Standard
* Validation coverage: Unit tests executed; notices checked manually only.
* Confidence and limitations: Medium for notices; lockout checked by reading the code only.

## Parent Decision Record

### Current Disposition

Accept with RV-001 as follow-up.

### Decision History

| ID | Event | Date |
|---|---|---|
| RD-001 | Review opened | 2026-11-07 |
| RD-002 | Residual work recorded; RV-001 routed to follow-up | 2026-11-07 |

## Findings and Proposed Routes

<!-- rpi:review id=RV-001 -->
### RV-001 [Medium]: Member notices have no automated tests

* Related scope: REQ-208, P01-T02, P01-T03
* Expected behavior: Hold-ready emails and courtesy reminders are covered by unit tests.
* Observed behavior and evidence: No test calls `Outbox.hold_ready` or `Outbox.queue_due_reminders`; the changes log cites a manual staging check only.
* Impact: Notice timing could regress silently.
* Resolution condition: Tests for both notices exist and pass.
* Proposed destination: follow-up
* Smallest useful next action: Add outbox tests with fixed dates.

## Validation Evidence

* pytest tests/test_holds_and_signin.py: 3 passed.

## Risks, Blockers, and Residual Work

* RV-001 is residual work; it does not block acceptance.

## Review Record

### Scope and Evidence

Plan, changes record and test results for HVE-TASK-032.

### Acceptance and Change Coverage

| Requirement | Plan task | Status |
|---|---|---|
| REQ-201 | P01-T01 | Conformant |
| REQ-207 | P01-T02 | Conformant |
| REQ-208 | P01-T02, P01-T03 | Residual work |
| Reading history (BRD 4.10) | P01-T04 | Conformant |
