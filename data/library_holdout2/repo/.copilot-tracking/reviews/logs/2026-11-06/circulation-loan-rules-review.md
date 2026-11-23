# Review: Circulation loan rules

## Executive Summary

* Task ID: HVE-TASK-031
* Assessment: Loan limit, due dates, renewals and fines conform; the borrowing block is off by one cent.
* Why this matters: Members who owe exactly the threshold are wrongly refused.
* Review execution: Complete
* Assessed outcome: Defects found
* Review depth: Standard
* Validation coverage: Unit tests executed; one failure.
* Confidence and limitations: High for server code; the account page was read but not exercised.

## Parent Decision Record

### Current Disposition

Route RV-001 to rpi-implement; RV-002 to follow-up.

### Decision History

| ID | Event | Date |
|---|---|---|
| RD-001 | Review opened | 2026-11-06 |
| RD-002 | Defects found; RV-001 routed to rpi-implement | 2026-11-06 |

## Findings and Proposed Routes

<!-- rpi:review id=RV-001 -->
### RV-001 [High]: Member owing exactly the threshold is blocked

* Related scope: REQ-206, P02-T01
* Expected behavior: Borrowing is blocked only when unpaid fines are above 15.00.
* Observed behavior and evidence: `is_blocked()` compares with `>=`; tests/test_fines.py::test_member_owing_exactly_threshold_can_borrow fails.
* Impact: Members at exactly 15.00 cannot borrow or renew.
* Resolution condition: The failing test passes.
* Proposed destination: rpi-implement
* Smallest useful next action: Use a strict comparison in `is_blocked()`.

<!-- rpi:review id=RV-002 -->
### RV-002 [Low]: Account page renewal label not updated

* Related scope: REQ-204, P01-T02
* Expected behavior: The "Renew (n left)" label uses the server's renewal allowance.
* Observed behavior and evidence: frontend/account_page.js is listed in the P01-T02 references but was not changed; it still carries its own `RENEWALS_ALLOWED` constant.
* Impact: The label will be wrong as soon as the allowance changes.
* Resolution condition: The page reads the allowance from the loan response or the API.
* Proposed destination: follow-up
* Smallest useful next action: Return `renewalsRemaining` with each loan.

## Validation Evidence

* pytest tests/test_loans.py tests/test_fines.py: 12 passed, 1 failed.

## Risks, Blockers, and Residual Work

* RV-001 blocks acceptance.

## Review Record

### Scope and Evidence

Plan, changes record and test results for HVE-TASK-031.

### Acceptance and Change Coverage

| Requirement | Plan task | Status |
|---|---|---|
| REQ-202 | P01-T01 | Conformant |
| REQ-203 | P01-T01 | Conformant |
| REQ-204 | P01-T02 | Conformant with justified divergence |
| REQ-205 | P02-T01 | Conformant |
| REQ-206 | P02-T01 | Defects found |
