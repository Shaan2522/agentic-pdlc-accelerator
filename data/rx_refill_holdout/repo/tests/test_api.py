from datetime import date

from refills.api import RefillService
from refills.audit import AuditTrail
from refills.models import Prescription, RefillRequest
from refills.review_queue import PharmacistQueue

DOB = date(1990, 12, 5)


def _service(refills=2):
    rx = Prescription("RX-550210", DOB, "Synthetic-inhaler 100 mcg", days_supply=28,
                      last_filled_on=date(2026, 11, 1), refills_remaining=refills,
                      expires_on=date(2027, 11, 1))
    audit = AuditTrail()
    return rx, audit, RefillService({rx.rx_number: rx}, PharmacistQueue(), audit)


def test_accepted_refill_decrements_remaining():
    rx, _, service = _service(refills=2)
    response = service.request_refill(RefillRequest(rx.rx_number, DOB, date(2026, 11, 26)))
    assert response.status == 202
    assert rx.refills_remaining == 1


def test_every_decision_audited():
    """Verifies AC-107-01 for one accepted and one refused request."""
    rx, audit, service = _service()
    service.request_refill(RefillRequest(rx.rx_number, DOB, date(2026, 11, 26)))
    service.request_refill(RefillRequest(rx.rx_number, date(1990, 5, 12), date(2026, 11, 26)))

    assert [e.outcome for e in audit.entries] == ["accepted", "refused:identity-mismatch"]
    assert all(e.rx_number == "RX-550210" and e.actor == "system" for e in audit.entries)
