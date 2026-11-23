# RPI Plan: Circulation loan rules

## Task Metadata

* Task ID: HVE-TASK-031
* Task slug: circulation-loan-rules
* Plan date: 2026-11-03

## Executive Summary

Apply the lending BRD's loan limit, loan period, renewal, fine and borrowing-block rules in the
circulation service.

### What You May Not Know

* The online account page shows "Renew (n left)" from its own constant.

## Phase Checklist

<!-- rpi:phase id=P01 -->
### [x] P01: Loans and renewals

Goals:

* Limit concurrent loans, set due dates and support renewals.

Dependencies:

* None

Changes in the map: loans.py, config.py, library_calendar.py, account_page.js

<!-- rpi:task id=P01-T01 -->
#### [x] P01-T01: Loan limit and due dates

Goals:

* Refuse a checkout beyond the loan limit with a message that states the limit.
* Due date is the loan period after checkout, moved to the next opening day if the branch is closed.

Requirements:

* REQ-202
* REQ-203

Details:

* Read `MAX_LOANS` and `LOAN_PERIOD_DAYS` from `config.py`; use `BranchCalendar.next_opening_day`.

References:

* [loans.py](../../../src/circulation/loans.py)
* [config.py](../../../src/circulation/config.py)
* [library_calendar.py](../../../src/circulation/library_calendar.py)

Dependencies:

* None

<!-- rpi:task id=P01-T02 -->
#### [x] P01-T02: Renewals

Goals:

* Allow renewals up to the configured allowance, counted from the current due date.
* Refuse a renewal when another member has a hold on the title.
* Show the remaining renewals on the account page.

Requirements:

* REQ-204

Details:

* Add `renew()` to `loans.py` with `MAX_RENEWALS` in `config.py`; ask the hold queue whether anyone
  else is waiting.

References:

* [loans.py](../../../src/circulation/loans.py)
* [config.py](../../../src/circulation/config.py)
* [account_page.js](../../../frontend/account_page.js)

Dependencies:

* P01-T01

<!-- rpi:phase id=P02 -->
### [x] P02: Fines

Goals:

* Charge overdue fines and block borrowing above the threshold.

Dependencies:

* P01

Changes in the map: fines.py, config.py, loans.py

<!-- rpi:task id=P02-T01 -->
#### [x] P02-T01: Overdue fines and borrowing block

Goals:

* Fine per overdue day with a per-item cap.
* Members over the fine threshold cannot check out or renew.

Requirements:

* REQ-205
* REQ-206

Details:

* `overdue_fine()` and `is_blocked()` in `fines.py`; call `is_blocked()` from `checkout()` and `renew()`.

References:

* [fines.py](../../../src/circulation/fines.py)
* [config.py](../../../src/circulation/config.py)
* [loans.py](../../../src/circulation/loans.py)

Dependencies:

* P01-T02

## User Decisions and Requirements

| ID | Decision |
|---|---|
| D1 | All lending numbers live in `config.py` |
| D2 | Money amounts use `Decimal` |

## Risks and Open Questions

| Risk | Affected task | Mitigation |
|---|---|---|
| Account page allowance drifts from the server | P01-T02 | Change the page in the same task |

## Follow-Up Items

* Holds and member notices are planned separately (HVE-TASK-032).

## Handoff

Hand off to rpi-implement.
