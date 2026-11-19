# Task Research: KYC upload validation

| Field | Value |
|---|---|
| Date | 2026-11-09 |
| Researcher / agent | rpi-research |
| Output mode | Full |

## Executive Summary

The upload service has no server-side validation. REQ-014 requires PDF-only uploads up to 5 MB, REQ-011
requires a document category, REQ-015 requires a malware scan before storage and REQ-016 requires
AES-256 encryption at rest. Limits should be centralised in one configuration module.

## What You May Not Know

* The OpenAPI contract already exists and declares its own size limit for the `file` part.
* The frontend form enforces its own client-side size check.

## Findings

| ID | Evidence | Note |
|---|---|---|
| C1 | [src/kyc/api.py](../../../src/kyc/api.py) `handle_upload` | Single entry point for uploads |
| C2 | [api/openapi.yaml](../../../api/openapi.yaml) `x-max-size` | Contract limit must match the server limit |
| C3 | [frontend/upload_form.js](../../../frontend/upload_form.js) `MAX_FILE_SIZE` | Client-side limit duplicates the server limit |
| W1 | https://owasp.org/www-community/vulnerabilities/Unrestricted_File_Upload (retrieved 2026-11-09) | Validate type by MIME and extension |

## Recommendation and Alternatives

Validate category, MIME type, extension and size in `upload_validator.py` using constants from
`config.py`; scan content before writing to storage.

## Scope and Questions

| ID | Question | Status |
|---|---|---|
| Q1 | Does the 5 MB limit apply per file or per request? | Answered: per file |
| Q2 | Is MB decimal or binary? | Answered: binary (1,048,576 bytes) per BRD glossary |

## Decisions and Feedback

| ID | Decision | Rationale |
|---|---|---|
| D1 | Centralise limits in `src/kyc/config.py` | Single source for server, contract and UI |
| D2 | Scan before persisting any bytes | REQ-015 forbids infected content in storage |

## Risks and Open Questions

* Client-side and contract limits may drift from the server configuration.

## Planning Readiness and Next Step

Ready for rpi-plan.

## Research Record

Cycle 1, waves 1-3 complete.
