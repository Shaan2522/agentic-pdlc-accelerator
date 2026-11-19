# RPI Plan: KYC upload validation

## Task Metadata

* Task ID: HVE-TASK-007
* Task slug: kyc-upload-validation
* Plan date: 2026-11-10

## Executive Summary

Implement server-side validation, malware scanning and encrypted storage for KYC document uploads.

### What You May Not Know

* The OpenAPI contract and the frontend each carry their own copy of the size limit.

## Phase Checklist

<!-- rpi:phase id=P01 -->
### [x] P01: Upload validation

Goals:

* Enforce document category, file type and size on the server.

Dependencies:

* None

Changes in the map: upload_validator.py, config.py, openapi.yaml

<!-- rpi:task id=P01-T01 -->
#### [x] P01-T01: Enforce PDF type and size limit

Goals:

* Reject non-PDF files and files above the configured limit.

Requirements:

* REQ-014
* REQ-011

Details:

* Read limits from `config.py`; check MIME type and extension.

References:

* [upload_validator.py](../../../src/kyc/upload_validator.py)
* [config.py](../../../src/kyc/config.py)
* [openapi.yaml](../../../api/openapi.yaml)

Dependencies:

* None

<!-- rpi:task id=P01-T02 -->
#### [x] P01-T02: Clear rejection messages

Goals:

* Every rejection states its reason.

Requirements:

* REQ-014

Details:

* Return a human-readable message from `validate_upload`.

References:

* [upload_validator.py](../../../src/kyc/upload_validator.py)

Dependencies:

* P01-T01

<!-- rpi:phase id=P02 -->
### [x] P02: Scanning and storage

Goals:

* Scan every document before storage and encrypt stored objects.

Dependencies:

* P01

Changes in the map: scanner.py, storage.py, api.py

<!-- rpi:task id=P02-T01 -->
#### [x] P02-T01: Scan before storage

Goals:

* No infected content is ever written to storage.

Requirements:

* REQ-015

Details:

* Call the scanner before `DocumentStore.put`.

References:

* [scanner.py](../../../src/kyc/scanner.py)
* [api.py](../../../src/kyc/api.py)

Dependencies:

* P01-T01

<!-- rpi:task id=P02-T02 -->
#### [x] P02-T02: Encrypt stored documents

Goals:

* Stored objects use AES-256 server-side encryption.

Requirements:

* REQ-016

Details:

* Set the encryption attribute from configuration.

References:

* [storage.py](../../../src/kyc/storage.py)
* [config.py](../../../src/kyc/config.py)

Dependencies:

* None

## User Decisions and Requirements

| ID | Decision |
|---|---|
| D1 | Limits live in `config.py` |
| D2 | Scan before persisting any bytes |

## Planning Readiness and Next Step

Ready for rpi-implement.

## Risks and Open Questions

| Risk | Affected task | Mitigation |
|---|---|---|
| Contract and UI limits drift from server limit | P01-T01 | Update openapi.yaml in the same change |

## Follow-Up Items

* Email notification (REQ-018) is out of scope for this task.

## Handoff

Hand off to rpi-implement.
