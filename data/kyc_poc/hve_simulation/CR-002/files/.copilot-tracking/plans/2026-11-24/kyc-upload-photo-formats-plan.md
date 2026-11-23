# RPI Plan: KYC upload photo formats (CR-002)

## Task Metadata

* Task ID: HVE-TASK-009
* Task slug: kyc-upload-photo-formats
* Plan date: 2026-11-24
* Change request: CR-002

## Executive Summary

Implement CR-002: accept PDF, JPG and PNG documents up to 10 MB in the server, the API contract and the upload
form, update the boundary tests and the customer-facing text.

### What You May Not Know

* The frontend limit was decimal; it becomes binary to match the server.

## Phase Checklist

<!-- rpi:phase id=P01 -->
### [x] P01: New formats and limit

Goals:

* Server, contract and UI agree on PDF, JPG and PNG up to 10 MB.

Dependencies:

* None

Changes in the map: config.py, upload_validator.py, openapi.yaml, upload_form.js

<!-- rpi:task id=P01-T01 -->
#### [x] P01-T01: Raise the limit and add photo formats

Goals:

* Accept PDF, JPG and PNG up to 10 MB; reject everything else with a clear message.

Requirements:

* REQ-014

Details:

* Change `config.py`; update the validator message.

References:

* [config.py](../../../src/kyc/config.py)
* [upload_validator.py](../../../src/kyc/upload_validator.py)

Dependencies:

* None

<!-- rpi:task id=P01-T02 -->
#### [x] P01-T02: Align the API contract and the upload form

Goals:

* The contract and the form advertise the same types and limit as the server.

Requirements:

* REQ-014

Details:

* Update `x-max-size`, the description and the encoding in the contract; `MAX_FILE_SIZE` and `accept` in the form.

References:

* [openapi.yaml](../../../api/openapi.yaml)
* [upload_form.js](../../../frontend/upload_form.js)

Dependencies:

* P01-T01

<!-- rpi:phase id=P02 -->
### [x] P02: Tests and customer text

Goals:

* Boundary tests cover the new limit and formats; customer text states the new rule.

Dependencies:

* P01

Changes in the map: test_upload_validator.py, customer-faq.md, support-macros.md

<!-- rpi:task id=P02-T01 -->
#### [x] P02-T01: Boundary and format tests

Goals:

* Tests at exactly 10 MB and one byte above, for each accepted format and for a rejected format.

Requirements:

* REQ-014

Details:

* Each test declares the acceptance criterion it verifies.

References:

* [test_upload_validator.py](../../../tests/test_upload_validator.py)

Dependencies:

* P01-T01

<!-- rpi:task id=P02-T02 -->
#### [x] P02-T02: Customer-facing text

Goals:

* The FAQ and the support macros state PDF, JPG or PNG up to 10 MB.

Requirements:

* REQ-014

Details:

* Update the format answer and the rejection macro.

References:

* [customer-faq.md](../../../docs/customer-faq.md)
* [support-macros.md](../../../docs/support-macros.md)

Dependencies:

* None

## User Decisions and Requirements

| ID | Decision |
|---|---|
| D1 | Accept `.jpg`, `.jpeg` and `.png` |

## Planning Readiness and Next Step

Ready for rpi-implement.

## Risks and Open Questions

| Risk | Affected task | Mitigation |
|---|---|---|
| Minimum photo resolution undecided | P01-T01 | Product owner follow-up |

## Follow-Up Items

* Minimum resolution for photos (CR-002 open question).

## Handoff

Hand off to rpi-implement.
