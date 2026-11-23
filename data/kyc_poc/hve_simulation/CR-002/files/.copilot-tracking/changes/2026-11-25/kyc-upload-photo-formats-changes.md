# RPI Changes: KYC upload photo formats (CR-002)

## Metadata

* Task ID: HVE-TASK-009
* Related plan: [kyc-upload-photo-formats-plan.md](../../plans/2026-11-24/kyc-upload-photo-formats-plan.md)
* Implementation date: 2026-11-25
* Change request: CR-002

## Execution Status

* Status: Complete
* Declared invocation scope: P01, P02
* Completed scope markers: P01-T01, P01-T02, P02-T01, P02-T02
* All remaining active-plan markers: None
* Status basis: Validation record below

## Execution Summary

PDF, JPG and PNG documents up to 10 MB are accepted by the server, the contract and the form.

## Completed Work

### Raise the limit and add photo formats

* Related phase or task: P01-T01
* Files: [src/kyc/config.py](../../../src/kyc/config.py), [src/kyc/upload_validator.py](../../../src/kyc/upload_validator.py)
* Behavior or functionality changed: PDF, JPG and PNG up to 10 MB are accepted; other formats are rejected.
* Validation: Passed - tests/test_upload_validator.py

### Align the API contract and the upload form

* Related phase or task: P01-T02
* Files: [api/openapi.yaml](../../../api/openapi.yaml), [frontend/upload_form.js](../../../frontend/upload_form.js)
* Behavior or functionality changed: Contract and form list the new types and the 10 MB limit.
* Validation: Passed - manual contract review

### Boundary and format tests

* Related phase or task: P02-T01
* Files: [tests/test_upload_validator.py](../../../tests/test_upload_validator.py)
* Behavior or functionality changed: Tests at 10 MB and 10 MB + 1 byte for PDF, JPG and PNG.
* Validation: Passed - tests/test_upload_validator.py

### Customer-facing text

* Related phase or task: P02-T02
* Files: [docs/customer-faq.md](../../../docs/customer-faq.md), [docs/support-macros.md](../../../docs/support-macros.md)
* Behavior or functionality changed: Customer text states PDF, JPG or PNG up to 10 MB.
* Validation: Passed - content review

## Implementation-Time Plan Updates

* None.

## Business Alignment

Aligned with REQ-014 v2 (CR-002).

## Validation Record

| Check | Command | Result |
|---|---|---|
| Unit tests | pytest tests/test_upload_validator.py | Passed |

## Pre-Review Reconciliation

None.

## Blockers

* None

## Remaining Work

* None

## Follow-Up Items

* Minimum photo resolution (open question on CR-002).

## Return-to-Caller State

Ready for rpi-review.
