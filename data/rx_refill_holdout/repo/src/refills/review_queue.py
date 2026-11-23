"""Pharmacist review for controlled medications."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from refills.models import Order


@dataclass
class PharmacistQueue:
    pending: list[Order] = field(default_factory=list)

    def route(self, order: Order) -> Order:
        if order.controlled:
            order.status = "pharmacist-review"
            self.pending.append(order)
        else:
            order.status = "in-preparation"
        return order

    def sign_off(self, order: Order, pharmacist: str) -> Order:
        order.signed_off_by = pharmacist
        order.status = "in-preparation"
        if order in self.pending:
            self.pending.remove(order)
        return order


def mark_ready(order: Order, today: date) -> Order:
    if order.controlled and not order.signed_off_by:
        raise PermissionError(f"Order {order.order_id} needs pharmacist sign-off before it can be marked ready")
    order.status = "ready"
    order.ready_on = today
    return order
