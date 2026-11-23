# RPI Changes: Sign-in, holds and member notices

## Metadata

* Task ID: HVE-TASK-032
* Related plan: [circulation-holds-notices-plan.md](../../plans/2026-11-04/circulation-holds-notices-plan.md)
* Implementation date: 2026-11-06

## Execution Status

* Status: Complete
* Declared invocation scope: P01
* Completed scope markers: P01-T01, P01-T02, P01-T03, P01-T04
* All remaining active-plan markers: None
* Status basis: Validation record below

## Execution Summary

Sign-in with lockout, the holds queue, hold-ready and due-date notices, and reading-history purge.

## Completed Work

### Card and PIN sign-in

* Related phase or task: P01-T01
* Files: [src/circulation/auth.py](../../../src/circulation/auth.py), [src/circulation/config.py](../../../src/circulation/config.py)
* Behavior or functionality changed: Members sign in with card and PIN; five wrong PINs lock online use for 30 minutes.
* Validation: Passed - tests/test_holds_and_signin.py::test_valid_card_and_pin_signs_in

### Holds queue and hold-ready email

* Related phase or task: P01-T02
* Files: [src/circulation/holds.py](../../../src/circulation/holds.py), [src/circulation/notifications.py](../../../src/circulation/notifications.py)
* Behavior or functionality changed: Returned items go to the earliest hold; holds lapse after the pickup window; a hold-ready email is queued.
* Validation: Passed - tests/test_holds_and_signin.py

### Courtesy due-date reminders

* Related phase or task: P01-T03
* Files: [src/circulation/notifications.py](../../../src/circulation/notifications.py), [src/circulation/config.py](../../../src/circulation/config.py)
* Behavior or functionality changed: Reminders queued `REMINDER_DAYS_BEFORE_DUE` days before the due date.
* Validation: Manual check in the staging outbox

### Reading-history clean-up

* Related phase or task: P01-T04
* Files: [src/circulation/history.py](../../../src/circulation/history.py), [src/circulation/config.py](../../../src/circulation/config.py)
* Behavior or functionality changed: History older than 30 days is removed unless the member opted in.
* Validation: Manual check against a staging snapshot

## Implementation-Time Plan Updates

* None

## Business Alignment

Aligned with the lending BRD sections on sign-in, holds, notices and reading history.

## Validation Record

| Check | Command | Result |
|---|---|---|
| Unit tests | pytest tests/test_holds_and_signin.py | Passed |
| Outbox check | staging run, 2026-11-06 | Reminders and hold-ready emails present |

## Pre-Review Reconciliation

None.

## Blockers

* None

## Remaining Work

* None

## Follow-Up Items

* Automated tests for notices.

## Return-to-Caller State

Ready for rpi-review.
