from datetime import date, timedelta

import pytest

from refills.api import RefillService
from refills.audit import AuditTrail
from refills.models import Order, Prescription, RefillRequest
from refills.pickup import sweep_uncollected
from refills.review_queue import PharmacistQueue, mark_ready

DOB = date(1971, 8, 2)


def _controlled_rx():
    return Prescription("RX-880431", DOB, "Synthetic-opioid 5 mg", days_supply=14,
                        last_filled_on=date(2026, 11, 1), refills_remaining=2,
                        expires_on=date(2027, 2, 1), controlled=True)


@pytest.mark.verifies("AC-104-01")
def test_controlled_refill_goes_to_pharmacist_queue():
    rx = _controlled_rx()                       # supply ends 2026-11-15
    queue = PharmacistQueue()
    service = RefillService({rx.rx_number: rx}, queue, AuditTrail())

    response = service.request_refill(RefillRequest(rx.rx_number, DOB, date(2026, 11, 11)))

    assert response.status == 202
    assert response.body["order_status"] == "pharmacist-review"
    assert [o.order_id for o in queue.pending] == [response.body["order_id"]]


def test_controlled_refill_cannot_be_ready_without_signoff():
    order = Order("ORD-00042", "RX-880431", controlled=True, status="pharmacist-review")
    with pytest.raises(PermissionError):
        mark_ready(order, date(2026, 11, 12))
    PharmacistQueue().sign_off(order, "pharmacist.lee")
    assert mark_ready(order, date(2026, 11, 12)).status == "ready"


def test_uncollected_order_returned_to_stock_after_hold():
    """Verifies AC-106-02: after the hold period the order goes back to stock and the refill is restored."""
    rx = _controlled_rx()
    order = Order("ORD-00043", rx.rx_number, controlled=True, status="ready", ready_on=date(2026, 11, 2))

    returned = sweep_uncollected([order], {rx.rx_number: rx}, today=date(2026, 11, 2) + timedelta(days=11))

    assert returned == [order]
    assert order.status == "returned"
    assert rx.refills_remaining == 3
