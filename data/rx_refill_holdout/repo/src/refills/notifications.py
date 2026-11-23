"""Ready-for-pickup messages."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from refills import config
from refills.models import Order


@dataclass
class Patient:
    patient_id: str
    preferred_channel: str          # "sms" or "email"
    phone: str | None = None
    email: str | None = None
    opted_out: bool = False


@dataclass
class Outbox:
    messages: list[dict] = field(default_factory=list)


def normalise_phone(raw: str) -> str:
    digits = re.sub(r"\D", "", raw)
    if raw.strip().startswith("+"):
        return "+" + digits
    return config.DEFAULT_COUNTRY_CODE + digits.lstrip("0")


def notify_ready(order: Order, patient: Patient, outbox: Outbox) -> dict | None:
    if patient.opted_out:
        return None
    address = normalise_phone(patient.phone) if patient.preferred_channel == "sms" else patient.email
    message = {
        "channel": patient.preferred_channel,
        "to": address,
        "text": f"Your prescription {order.rx_number} is ready for pickup.",
    }
    outbox.messages.append(message)
    return message
