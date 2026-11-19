# Review: KYC upload validation

## Executive Summary

* Assessment: Validation and encryption conform; scan ordering does not.
* Why this matters: Infected content can reach storage, violating REQ-015.
* Review execution: Complete
* Assessed outcome: Defects found
* Review depth: Standard
* Validation coverage: Unit tests executed; one failure.
* Confidence and limitations: High for server code; frontend not in scope.

## Parent Decision Record

### Current Disposition

Route RV-001 to rpi-implement.

### Decision History

| ID | Event | Date |
|---|---|---|
| RD-001 | Review opened | 2026-11-13 |
| RD-002 | Defects found; routed to rpi-implement | 2026-11-13 |

## Findings and Proposed Routes

<!-- rpi:review id=RV-001 -->
### RV-001 [High]: Infected documents reach storage before the scan verdict

* Related scope: REQ-015, P02-T01
* Expected behavior: Content is scanned before any write to storage.
* Observed behavior and evidence: `handle_upload` calls `DocumentStore.put` before `scan`; tests/test_scanner_storage.py::test_infected_document_never_stored fails.
* Impact: Malware is persisted, then deleted.
* Resolution condition: The failing test passes and the scan precedes the write.
* Proposed destination: rpi-implement
* Smallest useful next action: Move the scan above the storage write.

<!-- rpi:review id=RV-002 -->
### RV-002 [Low]: OpenAPI contract size limit not updated

* Related scope: REQ-014, P01-T01
* Expected behavior: The contract limit matches configuration.
* Observed behavior and evidence: openapi.yaml was listed in the plan references but not changed.
* Impact: Client generators may advertise a different limit.
* Resolution condition: Contract and configuration agree.
* Proposed destination: follow-up
* Smallest useful next action: Update `x-max-size` and the description.

## Validation Evidence

* pytest tests/: 12 passed, 1 failed.

## Risks, Blockers, and Residual Work

* RV-001 blocks acceptance.

## Review Record

### Scope and Evidence

Plan, changes record and test results for HVE-TASK-007.

### Acceptance and Change Coverage

| Requirement | Plan task | Status |
|---|---|---|
| REQ-014 | P01-T01, P01-T02 | Conformant |
| REQ-011 | P01-T01 | Conformant |
| REQ-015 | P02-T01 | Defects found |
| REQ-016 | P02-T02 | Conformant |
