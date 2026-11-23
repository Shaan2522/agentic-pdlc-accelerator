# Task Research: Circulation loan rules

| Field | Value |
|---|---|
| Date | 2026-11-02 |
| Researcher / agent | rpi-research |
| Output mode | Full |

## Executive Summary

Checkout in the current prototype has no limit, a fixed 14-day due date and no renewal or fine logic.
The lending BRD asks for a loan limit (REQ-202), a 21-day loan period that skips closure days (REQ-203),
renewals with a hold check (REQ-204), per-day overdue fines with a cap (REQ-205) and a borrowing block
above a fine threshold (REQ-206). All numbers should come from one configuration module so the desk,
kiosk and online account apply the same rules.

## What You May Not Know

* The online account page keeps its own copy of the renewal allowance for its "Renew (n left)" label.
* Closure days are entered by branch staff; the calendar module already exposes `next_opening_day`.

## Findings

| ID | Evidence | Note |
|---|---|---|
| C1 | [src/circulation/loans.py](../../../src/circulation/loans.py) `checkout` | Single checkout path for desk, kiosk and online |
| C2 | [src/circulation/library_calendar.py](../../../src/circulation/library_calendar.py) `BranchCalendar.next_opening_day` | Reusable for due-date adjustment |
| C3 | [frontend/account_page.js](../../../frontend/account_page.js) `RENEWALS_ALLOWED` | Duplicated renewal allowance in the UI |
| W1 | https://www.python.org/dev/peps/pep-0327/ (retrieved 2026-11-02) | Use `Decimal` for money amounts |

## Recommendation and Alternatives

Put limits, periods and money amounts in `config.py`; keep rule checks in `loans.py` and `fines.py`.
Alternative considered: storing the rules per branch in the database. Rejected for this release because
the BRD requires the same rules at every branch.

## Scope and Questions

| ID | Question | Status |
|---|---|---|
| Q1 | Is a renewal counted from the current due date or from the renewal date? | Answered: current due date (BRD 4.4) |
| Q2 | Does the borrowing block also stop renewals? | Answered: yes (BRD 4.6) |
| Q3 | Is the fine threshold inclusive? | Answered: block only above 15.00 |

## Decisions and Feedback

| ID | Decision | Rationale |
|---|---|---|
| D1 | Rules live in `src/circulation/config.py` | One source for desk, kiosk and online |
| D2 | Money uses `Decimal`, rounded to cents | Avoid float rounding in fines |

## Risks and Open Questions

* The account page label may drift from the server allowance.

## Planning Readiness and Next Step

Ready for rpi-plan.

## Research Record

Cycle 1, waves 1-2 complete.
