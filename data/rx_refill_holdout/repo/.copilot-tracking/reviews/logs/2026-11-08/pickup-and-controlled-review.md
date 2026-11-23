# Review: Controlled-medication review and pickup

## Executive Summary

* Assessment: Server behaviour conforms; the published order contract states a different hold period.
* Why this matters: Integrators reading the contract will show patients the wrong collection deadline.
* Review execution: Complete
* Assessed outcome: Residual work
* Review depth: Standard
* Validation coverage: Unit tests executed; all passed.
* Confidence and limitations: Opt-out path and the last day of the hold were checked by reading the code only.

## Parent Decision Record

### Current Disposition

RV-001 to follow-up.

### Decision History

| ID | Event | Date |
|---|---|---|
| RD-001 | Review opened | 2026-11-08 |
| RD-002 | Residual work recorded | 2026-11-08 |

## Findings and Proposed Routes

<!-- rpi:review id=RV-001 -->
### RV-001 [Low]: Order contract states a 14-day hold

* Related scope: REQ-106, P01-T03
* Expected behavior: The contract describes the same hold period as configuration.
* Observed behavior and evidence: api/openapi.yaml `Order.holdUntil` says 14 days; `PICKUP_HOLD_DAYS` is 10.
* Impact: Client apps may tell patients they have more time than they do.
* Resolution condition: Contract and configuration agree.
* Proposed destination: follow-up
* Smallest useful next action: Correct the `holdUntil` description.

## Validation Evidence

* pytest tests/test_review_and_pickup.py tests/test_notifications.py: all passed.

## Review Record

### Scope and Evidence

Plan, changes record and test results for HVE-TASK-022.

### Acceptance and Change Coverage

| Requirement | Plan task | Status |
|---|---|---|
| REQ-104 | P01-T01 | Conformant |
| REQ-105 | P01-T02 | Conformant |
| REQ-106 | P01-T03 | Conformant with residual work |
