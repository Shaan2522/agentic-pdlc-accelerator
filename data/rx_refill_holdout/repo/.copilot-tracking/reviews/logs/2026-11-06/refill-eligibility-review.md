# Review: Refill eligibility rules

## Executive Summary

* Assessment: Identity, refill-count and decision-record behaviour conform; the expiry boundary and the portal form do not.
* Why this matters: Patients are refused on the last valid day of their prescription, and the portal invites requests the server will refuse.
* Review execution: Complete
* Assessed outcome: Defects found
* Review depth: Standard
* Validation coverage: Unit tests executed; one failure.
* Confidence and limitations: High for server code; the portal form was read, not executed.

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
### RV-001 [High]: Refill refused on the prescription's expiry date

* Related scope: REQ-109, P01-T01
* Expected behavior: A request made on the expiry date is accepted; only later requests are refused.
* Observed behavior and evidence: `check_eligibility` compares with `>=`; tests/test_eligibility.py::test_request_on_expiry_date_accepted fails.
* Impact: Patients lose the last day of a valid prescription.
* Resolution condition: The failing test passes.
* Proposed destination: rpi-implement
* Smallest useful next action: Change the comparison to a strict "after".

<!-- rpi:review id=RV-002 -->
### RV-002 [Medium]: Portal form uses a different early-refill window

* Related scope: REQ-103, P01-T02
* Expected behavior: The portal form enables the request button from the same day the server starts accepting requests.
* Observed behavior and evidence: web/refill_form.js keeps `EARLIEST_REQUEST_DAYS = 10` although the plan step listed it; the server uses 7 days from configuration.
* Impact: Patients 8 to 10 days from running out can submit and are then refused.
* Resolution condition: The form and the server use the same window.
* Proposed destination: follow-up
* Smallest useful next action: Serve the window length to the form or align the constant.

## Validation Evidence

* pytest tests/: 15 passed, 1 failed.

## Risks, Blockers, and Residual Work

* RV-001 blocks acceptance.

## Review Record

### Scope and Evidence

Plan, changes record and test results for HVE-TASK-021.

### Acceptance and Change Coverage

| Requirement | Plan task | Status |
|---|---|---|
| REQ-101 | P01-T01 | Conformant |
| REQ-109 | P01-T01 | Defects found |
| REQ-102 | P01-T02, P02-T01 | Conformant |
| REQ-103 | P01-T02 | Defects found |
| Decision records | P02-T01 | Conformant |
