# Task Research: KYC upload photo formats (CR-002)

| Field | Value |
|---|---|
| Date | 2026-11-24 |
| Researcher / agent | rpi-research |
| Output mode | Full |
| Change request | CR-002 |

## Executive Summary

CR-002 changes REQ-014 from PDF-only uploads up to 5 MB to PDF, JPG or PNG uploads up to 10 MB. The input was
the HVE Assurance change package for CR-002. The limit and the accepted types live in `config.py`, but the
OpenAPI contract, the frontend form, the validator tests and two customer-facing documents carry their own copies.

## What You May Not Know

* The frontend limit is decimal (5,000,000 bytes) while the server limit is binary.
* The customer FAQ and the support macros state the old format and size.

## Findings

| ID | Evidence | Note |
|---|---|---|
| C1 | [src/kyc/config.py](../../../src/kyc/config.py) `MAX_UPLOAD_SIZE_BYTES` | Server limit and allowed types |
| C2 | [api/openapi.yaml](../../../api/openapi.yaml) `x-max-size` | Contract must list the new media types |
| C3 | [frontend/upload_form.js](../../../frontend/upload_form.js) `MAX_FILE_SIZE` | Client limit and `accept` attribute |
| C4 | [tests/test_upload_validator.py](../../../tests/test_upload_validator.py) | Boundary tests hard-code 5 MB |
| C5 | [docs/customer-faq.md](../../../docs/customer-faq.md), [docs/support-macros.md](../../../docs/support-macros.md) | Customer-facing text |

## Recommendation and Alternatives

Change the limit and the types in `config.py`, align the contract and the form with it, and rewrite the boundary
tests against 10 MB with JPG and PNG cases.

## Scope and Questions

| ID | Question | Status |
|---|---|---|
| Q1 | Does the 10 MB limit apply per file or per request? | Answered: per file, as before |
| Q2 | Minimum photo resolution? | Open: product owner decision, out of scope for this task |

## Decisions and Feedback

| ID | Decision | Rationale |
|---|---|---|
| D1 | Accept `.jpg`, `.jpeg` and `.png` | Same MIME type for both JPEG extensions |

## Risks and Open Questions

* The malware scanner must handle image files (REQ-015); the existing scanner is content-agnostic.

## Planning Readiness and Next Step

Ready for rpi-plan.

## Research Record

Cycle 1, waves 1-2 complete.
