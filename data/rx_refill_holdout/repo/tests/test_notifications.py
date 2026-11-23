from refills.models import Order
from refills.notifications import Outbox, Patient, normalise_phone, notify_ready


def test_ready_notification_queued():
    # Covers AC-105-01
    outbox = Outbox()
    patient = Patient("PT-0091", preferred_channel="email", email="patient.0091@example.invalid")
    notify_ready(Order("ORD-00007", "RX-700112", controlled=False, status="ready"), patient, outbox)

    assert len(outbox.messages) == 1
    assert outbox.messages[0]["channel"] == "email"
    assert outbox.messages[0]["to"] == "patient.0091@example.invalid"


def test_phone_number_normalised_to_e164():
    assert normalise_phone("(555) 010-4477") == "+15550104477"
    assert normalise_phone("+44 7700 900123") == "+447700900123"
