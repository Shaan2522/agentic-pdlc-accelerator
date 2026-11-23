"""Returns uncollected orders to stock once the hold period ends."""

from __future__ import annotations

from datetime import date, timedelta

from refills import config
from refills.models import Order, Prescription


def hold_expired(order: Order, today: date) -> bool:
    return order.ready_on is not None and today > order.ready_on + timedelta(days=config.PICKUP_HOLD_DAYS)


def sweep_uncollected(orders: list[Order], prescriptions: dict[str, Prescription], today: date) -> list[Order]:
    returned = []
    for order in orders:
        if order.status == "ready" and hold_expired(order, today):
            order.status = "returned"
            prescriptions[order.rx_number].refills_remaining += 1
            returned.append(order)
    return returned
