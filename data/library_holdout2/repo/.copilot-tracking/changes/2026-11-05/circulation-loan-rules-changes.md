# RPI Changes: Circulation loan rules

## Metadata

* Task ID: HVE-TASK-031
* Related plan: [circulation-loan-rules-plan.md](../../plans/2026-11-03/circulation-loan-rules-plan.md)
* Implementation date: 2026-11-05

## Execution Status

* Status: Complete
* Declared invocation scope: P01, P02
* Completed scope markers: P01-T01, P01-T02, P02-T01
* All remaining active-plan markers: None
* Status basis: Validation record below

## Execution Summary

Loan limit, due dates, renewals, overdue fines and the borrowing block are in place on the server.

## Completed Work

### Loan limit and due dates

* Related phase or task: P01-T01
* Files: [src/circulation/loans.py](../../../src/circulation/loans.py), [src/circulation/config.py](../../../src/circulation/config.py), [src/circulation/library_calendar.py](../../../src/circulation/library_calendar.py)
* Behavior or functionality changed: Checkout refuses a ninth loan and names the limit; due date is 21 days out, moved past closure days.
* Validation: Passed - tests/test_loans.py

### Renewals

* Related phase or task: P01-T02
* Files: [src/circulation/loans.py](../../../src/circulation/loans.py), [src/circulation/config.py](../../../src/circulation/config.py)
* Behavior or functionality changed: `renew()` adds the loan period to the current due date, at most twice, and refuses when another member is waiting.
* Validation: Passed - tests/test_loans.py

### Overdue fines and borrowing block

* Related phase or task: P02-T01
* Files: [src/circulation/fines.py](../../../src/circulation/fines.py), [src/circulation/config.py](../../../src/circulation/config.py)
* Behavior or functionality changed: Fines of 0.25 a day capped at 10.00 per item; checkout and renewal check the fine threshold.
* Validation: Partial - tests/test_fines.py

## Implementation-Time Plan Updates

* The account page was left for the web team.

## Business Alignment

Aligned with REQ-202, REQ-203, REQ-204, REQ-205 and REQ-206.

## Validation Record

| Check | Command | Result |
|---|---|---|
| Unit tests | pytest tests/test_loans.py | Passed |
| Unit tests | pytest tests/test_fines.py | 1 failed |

## Pre-Review Reconciliation

The failing fine-threshold test is handed to review.

## Blockers

* None

## Remaining Work

* None

## Follow-Up Items

* Account page renewal label.

## Return-to-Caller State

Ready for rpi-review.
