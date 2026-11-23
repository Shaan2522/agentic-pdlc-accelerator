"""Refill request endpoint (framework-free handler)."""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field

from refills.audit import AuditTrail
from refills.eligibility import check_eligibility
from refills.models import Order, Prescription, RefillRequest
from refills.review_queue import PharmacistQueue


@dataclass
class Response:
    status: int
    body: dict = field(default_factory=dict)


class RefillService:
    def __init__(self, prescriptions: dict[str, Prescription], queue: PharmacistQueue, audit: AuditTrail):
        self.prescriptions = prescriptions
        self.queue = queue
        self.audit = audit
        self._ids = itertools.count(1)

    def request_refill(self, request: RefillRequest) -> Response:
        rx = self.prescriptions.get(request.rx_number)
        if rx is None:
            return Response(404, {"reason": "unknown-prescription"})
        decision = check_eligibility(rx, request)
        if not decision.accepted:
            self.audit.record(rx.rx_number, "system", f"refused:{decision.reason}")
            status = 403 if decision.reason == "identity-mismatch" else 422
            return Response(status, {"reason": decision.reason, "message": decision.message})
        rx.refills_remaining -= 1
        order = self.queue.route(Order(f"ORD-{next(self._ids):05d}", rx.rx_number, rx.controlled))
        self.audit.record(rx.rx_number, "system", "accepted")
        return Response(202, {"order_id": order.order_id, "order_status": order.status})
