# RPI Changes: Controlled-medication review and pickup

## Metadata

* Task ID: HVE-TASK-022
* Related plan: [pickup-and-controlled-plan.md](../../plans/2026-11-04/pickup-and-controlled-plan.md)
* Implementation date: 2026-11-07

## Execution Status

* Status: Complete
* Declared invocation scope: P01
* Completed scope markers: P01-T01, P01-T02, P01-T03
* All remaining active-plan markers: None
* Status basis: Validation record below

## Completed Work

### Review queue

* Related phase or task: P01-T01
* Files: [src/refills/review_queue.py](../../../src/refills/review_queue.py)
* Behavior or functionality changed: Controlled orders enter the pharmacist queue; they cannot be marked ready before sign-off.
* Validation: Passed - tests/test_review_and_pickup.py

### Pickup message

* Related phase or task: P01-T02
* Files: [src/refills/notifications.py](../../../src/refills/notifications.py)
* Behavior or functionality changed: A message with the prescription number only is queued on the preferred channel unless the patient opted out.
* Validation: Passed - tests/test_notifications.py

### Hold sweep

* Related phase or task: P01-T03
* Files: [src/refills/pickup.py](../../../src/refills/pickup.py), [src/refills/config.py](../../../src/refills/config.py)
* Behavior or functionality changed: Orders still ready after the hold period are returned and the refill is added back.
* Validation: Passed - tests/test_review_and_pickup.py::test_uncollected_order_returned_to_stock_after_hold

## Validation Record

| Check | Command | Result |
|---|---|---|
| Unit tests | pytest tests/test_review_and_pickup.py tests/test_notifications.py | Passed |

## Blockers

* None

## Remaining Work

* None

## Follow-Up Items

* None

## Return-to-Caller State

Ready for rpi-review.
