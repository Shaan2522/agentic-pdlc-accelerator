# RPI Plan: Refill eligibility rules

## Task Metadata

* Task ID: HVE-TASK-021
* Task slug: refill-eligibility
* Plan date: 2026-11-03

## Executive Summary

Add a server-side eligibility decision for refill requests and expose it through the refill
endpoint, recording each decision.

## Phase Checklist

<!-- rpi:phase id=P01 -->
### [x] P01: Eligibility rules

Goals:

* Every refill request gets an accept or refuse decision with a reason code.

Dependencies:

* None

<!-- rpi:task id=P01-T01 -->
#### [x] P01-T01: Identity and expiry checks

Goals:

* Refuse requests with a mismatched date of birth or against an expired prescription.

Requirements:

* REQ-101
* REQ-109

Details:

* Compare the submitted date of birth with the prescription record first.
* Treat the expiry date as the last valid day.

References:

* [eligibility.py](../../../src/refills/eligibility.py)

Dependencies:

* None

<!-- rpi:task id=P01-T02 -->
#### [x] P01-T02: Remaining refills and early-refill window

Goals:

* Refuse requests with no refills left or made before the window opens, and tell the patient when they can try again.

Requirements:

* REQ-102
* REQ-103

Details:

* Read the window length from configuration.
* Make the portal form use the same window length as the server.

References:

* [eligibility.py](../../../src/refills/eligibility.py)
* [config.py](../../../src/refills/config.py)
* [refill_form.js](../../../web/refill_form.js)

Dependencies:

* P01-T01

<!-- rpi:phase id=P02 -->
### [x] P02: Refill endpoint

Goals:

* Expose the decision to the portal and counter system.

Dependencies:

* P01

<!-- rpi:task id=P02-T01 -->
#### [x] P02-T01: Refill request handler

Goals:

* Accepted requests create an order and use up one refill.

Requirements:

* Every accept or refuse decision must leave a record of the prescription number, who decided, when, and the outcome.

Details:

* Return 403 for an identity mismatch and 422 for other refusals.
* Write the decision record on every path after the prescription is found.

References:

* [api.py](../../../src/refills/api.py)
* [audit.py](../../../src/refills/audit.py)

Dependencies:

* P01-T02

## User Decisions and Requirements

| ID | Decision |
|---|---|
| D1 | Controlled medications use the same window in this release |

## Risks and Open Questions

* Payers may change their permitted dates; the window must stay configurable.

## Follow-Up Items

* None.

## Handoff

Hand off to rpi-implement.
