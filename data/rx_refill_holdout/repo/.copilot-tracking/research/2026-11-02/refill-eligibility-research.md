# Task Research: Refill eligibility rules

| Field | Value |
|---|---|
| Date | 2026-11-02 |
| Researcher / agent | rpi-research |
| Output mode | Full |

## Executive Summary

The portal needs a server-side decision on every refill request. The BRD sets four gates: the date
of birth must match (REQ-101), a refill must be left (REQ-102), the request must fall inside the
early-refill window of 7 days before the supply end date (REQ-103), and the prescription must not
have expired (REQ-109). None of these is enforced today; the portal form only hides the button.

## What You May Not Know

* The patient portal form already applies its own client-side window before it calls the API.
* A nightly reminder job already exists and computes its own date from the supply end date.
* The prescription record already carries a `controlled` flag, used later by the pickup work.

## Findings

| ID | Evidence | Note |
|---|---|---|
| C1 | [src/refills/models.py](../../../src/refills/models.py) `Prescription.supply_ends_on` | Supply end date is derived, not stored |
| C2 | [web/refill_form.js](../../../web/refill_form.js) `EARLIEST_REQUEST_DAYS` | Client-side window constant |
| C3 | [src/refills/reminders.py](../../../src/refills/reminders.py) `REMINDER_LEAD` | Independent reminder lead time |
| W1 | https://example.invalid/payer-early-refill-guidance (retrieved 2026-11-02) | Payers refuse reimbursement for early fills |

## Recommendation and Alternatives

Put all four gates in one `check_eligibility` function that returns a decision with a reason code
and a patient-facing message. Keep the window length in `config.py`. Alternative considered:
enforce the window only in the portal form; rejected because the API is also used by the counter
system.

## Scope and Questions

| ID | Question | Status |
|---|---|---|
| Q1 | Is a request on the expiry date still valid? | Answered: yes, the expiry date is the last valid day |
| Q2 | Is the window counted in calendar days or 24-hour periods? | Answered: calendar days in branch local time |
| Q3 | Do controlled medications have a different window? | Answered: not in this release |

## Decisions and Feedback

| ID | Decision | Rationale |
|---|---|---|
| D1 | Single eligibility function with ordered checks | One place to audit and test |
| D2 | Window length in `src/refills/config.py` | Server and form should share one value |

## Risks and Open Questions

* The form constant and the server value can drift apart.

## Planning Readiness and Next Step

Ready for rpi-plan.

## Research Record

Cycle 1 complete.
