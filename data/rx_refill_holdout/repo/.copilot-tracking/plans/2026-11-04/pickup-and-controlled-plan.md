# RPI Plan: Controlled-medication review and pickup

## Task Metadata

* Task ID: HVE-TASK-022
* Task slug: pickup-and-controlled
* Plan date: 2026-11-04

## Executive Summary

Route controlled-medication refills through a pharmacist, tell patients when an order is ready,
and return uncollected orders to stock.

## Phase Checklist

<!-- rpi:phase id=P01 -->
### [x] P01: Review, notification and hold

Goals:

* Orders move from acceptance to pickup or back to stock without manual tracking.

Dependencies:

* HVE-TASK-021

<!-- rpi:task id=P01-T01 -->
#### [x] P01-T01: Pharmacist review queue

Goals:

* Controlled orders wait for a pharmacist sign-off before preparation can finish.

Requirements:

* REQ-104

Details:

* Route controlled orders to the queue; block `mark_ready` without a sign-off.

References:

* [review_queue.py](../../../src/refills/review_queue.py)

Dependencies:

* None

<!-- rpi:task id=P01-T02 -->
#### [x] P01-T02: Ready-for-pickup message

Goals:

* One message on the preferred channel when an order becomes ready.

Requirements:

* REQ-105
* The message text must not name the medicine.

Details:

* Honour the opt-out flag; normalise phone numbers before sending.

References:

* [notifications.py](../../../src/refills/notifications.py)

Dependencies:

* P01-T01

<!-- rpi:task id=P01-T03 -->
#### [x] P01-T03: Hold period and return to stock

Goals:

* Uncollected orders go back to stock and the refill is restored.

Requirements:

* REQ-106

Details:

* Nightly sweep compares today with the ready date plus the hold period.

References:

* [pickup.py](../../../src/refills/pickup.py)
* [config.py](../../../src/refills/config.py)

Dependencies:

* None

## User Decisions and Requirements

| ID | Decision |
|---|---|
| D1 | The hold period counts from the day the order is marked ready |

## Follow-Up Items

* None.

## Handoff

Hand off to rpi-implement.
