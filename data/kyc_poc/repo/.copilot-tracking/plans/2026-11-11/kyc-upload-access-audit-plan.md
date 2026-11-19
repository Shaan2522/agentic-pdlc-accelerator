# RPI Plan: KYC upload access control and audit

## Task Metadata

* Task ID: HVE-TASK-008
* Task slug: kyc-upload-access-audit
* Plan date: 2026-11-11

## Executive Summary

Restrict the upload journey to authenticated customers, audit every upload attempt and make the upload
form usable without a mouse.

## Phase Checklist

<!-- rpi:phase id=P01 -->
### [x] P01: Access, audit and form

Goals:

* Protect the endpoint, record audit events and deliver an accessible form.

Dependencies:

* HVE-TASK-007

Changes in the map: api.py, audit.py, upload_form.js

<!-- rpi:task id=P01-T01 -->
#### [x] P01-T01: Require an active session

Goals:

* Unauthenticated callers receive HTTP 401.

Requirements:

* REQ-010

Details:

* Check the session in `open_upload_page` and `handle_upload`.

References:

* [api.py](../../../src/kyc/api.py)

Dependencies:

* None

<!-- rpi:task id=P01-T02 -->
#### [x] P01-T02: Audit every upload attempt

Goals:

* One audit event per attempt with customer reference, timestamp, file hash and outcome.

Requirements:

* REQ-019

Details:

* Add `AuditLog.record` and call it on every exit path after authentication.

References:

* [audit.py](../../../src/kyc/audit.py)
* [api.py](../../../src/kyc/api.py)

Dependencies:

* P01-T01

<!-- rpi:task id=P01-T03 -->
#### [x] P01-T03: Keyboard-operable upload form

Goals:

* The upload form is fully operable using only the keyboard.

Requirements:

* Upload page must be operable by keyboard only (accessibility).

Details:

* Native form controls with tab order; no mouse-only handlers.

References:

* [upload_form.js](../../../frontend/upload_form.js)

Dependencies:

* None

## User Decisions and Requirements

| ID | Decision |
|---|---|
| D1 | Reuse the online-banking session service |

## Planning Readiness and Next Step

Ready for rpi-implement.

## Follow-Up Items

* None.

## Handoff

Hand off to rpi-implement.
