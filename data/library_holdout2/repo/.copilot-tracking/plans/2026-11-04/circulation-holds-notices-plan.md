# RPI Plan: Sign-in, holds and member notices

## Task Metadata

* Task ID: HVE-TASK-032
* Task slug: circulation-holds-notices
* Plan date: 2026-11-04

## Executive Summary

Let members sign in with card and PIN, run the waiting list for titles, email members about ready
holds and upcoming due dates, and clear old reading history.

## Phase Checklist

<!-- rpi:phase id=P01 -->
### [x] P01: Sign-in, holds and notices

Goals:

* Members can sign in, queue for titles and receive notices.

Dependencies:

* None

Changes in the map: auth.py, holds.py, notifications.py, history.py, config.py

<!-- rpi:task id=P01-T01 -->
#### [x] P01-T01: Card and PIN sign-in

Goals:

* Valid card number and PIN signs the member in.
* Repeated wrong PINs lock the card for online use for a while.

Requirements:

* REQ-201

Details:

* Store PIN digests only; lockout threshold and duration in `config.py`.

References:

* [auth.py](../../../src/circulation/auth.py)
* [config.py](../../../src/circulation/config.py)

Dependencies:

* None

<!-- rpi:task id=P01-T02 -->
#### [x] P01-T02: Holds queue and hold-ready email

Goals:

* First come, first served; uncollected holds lapse and pass to the next member.
* Email the member when their item is waiting.

Requirements:

* REQ-207
* REQ-208

Details:

* `HoldQueue.item_returned` assigns the earliest hold and calls the notifier; `expire_uncollected`
  lapses holds past the pickup window.

References:

* [holds.py](../../../src/circulation/holds.py)
* [notifications.py](../../../src/circulation/notifications.py)

Dependencies:

* None

<!-- rpi:task id=P01-T03 -->
#### [x] P01-T03: Courtesy due-date reminders

Goals:

* Queue a reminder ahead of each due date.

Requirements:

* REQ-208

Details:

* Daily job calls `Outbox.queue_due_reminders` with the lead time from `config.py`.

References:

* [notifications.py](../../../src/circulation/notifications.py)
* [config.py](../../../src/circulation/config.py)

Dependencies:

* P01-T02

<!-- rpi:task id=P01-T04 -->
#### [x] P01-T04: Reading-history clean-up

Goals:

* Remove a member's loan history once it is older than the retention window, unless they asked us
  to keep it.

Requirements:

* Lending BRD, reading history: delete returned-loan history after 30 days unless the member opted in.

Details:

* Nightly `purge()` over history entries; opt-in set comes from the member record.

References:

* [history.py](../../../src/circulation/history.py)
* [config.py](../../../src/circulation/config.py)

Dependencies:

* None

## User Decisions and Requirements

| ID | Decision |
|---|---|
| D1 | E-mails are queued in an outbox; delivery is a separate mailer |

## Risks and Open Questions

| Risk | Affected task | Mitigation |
|---|---|---|
| Mailer outages delay notices | P01-T02, P01-T03 | Outbox is durable |

## Follow-Up Items

* Kiosk receipts are not covered by this task.

## Handoff

Hand off to rpi-implement.
