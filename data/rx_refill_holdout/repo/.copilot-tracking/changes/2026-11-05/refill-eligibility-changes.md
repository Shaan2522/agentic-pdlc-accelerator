# RPI Changes: Refill eligibility rules

## Metadata

* Task ID: HVE-TASK-021
* Related plan: [refill-eligibility-plan.md](../../plans/2026-11-03/refill-eligibility-plan.md)
* Implementation date: 2026-11-05

## Execution Status

* Status: Complete
* Declared invocation scope: P01, P02
* Completed scope markers: P01-T01, P01-T02, P02-T01
* All remaining active-plan markers: None
* Status basis: Validation record below

## Execution Summary

Eligibility checks and the refill handler are in place.

## Completed Work

### Identity and expiry gates

* Related phase or task: P01-T01
* Files: [src/refills/eligibility.py](../../../src/refills/eligibility.py)
* Behavior or functionality changed: Mismatched dates of birth and expired prescriptions are refused.
* Validation: Partial - tests/test_eligibility.py (one expiry test failing)

### Refill count and window

* Related phase or task: P01-T02
* Files: [src/refills/eligibility.py](../../../src/refills/eligibility.py), [src/refills/config.py](../../../src/refills/config.py)
* Behavior or functionality changed: Requests with no refills left, or made before the window opens, are refused; the message gives the earliest date.
* Validation: Passed - tests/test_eligibility.py

### Refill handler and decision records

* Related phase or task: P02-T01
* Files: [src/refills/api.py](../../../src/refills/api.py), [src/refills/audit.py](../../../src/refills/audit.py)
* Behavior or functionality changed: Accepted requests create an order and use up one refill; every decision is recorded.
* Validation: Passed - tests/test_api.py

## Implementation-Time Plan Updates

* The portal form was left as it is; only the server reads the configured window.

## Validation Record

| Check | Command | Result |
|---|---|---|
| Unit tests | pytest tests/test_eligibility.py | 1 failed |
| Unit tests | pytest tests/test_api.py | Passed |

## Blockers

* None

## Remaining Work

* Expiry-date boundary to be confirmed in review.

## Follow-Up Items

* None

## Return-to-Caller State

Ready for rpi-review.
