"""Nightly job: remind patients that they can order their next refill."""

from __future__ import annotations

from datetime import date, timedelta

from refills.models import Prescription

REMINDER_LEAD = timedelta(days=7)


def reminder_date(rx: Prescription) -> date:
    return rx.supply_ends_on - REMINDER_LEAD


def due_reminders(prescriptions: list[Prescription], today: date) -> list[Prescription]:
    return [rx for rx in prescriptions if rx.refills_remaining > 0 and reminder_date(rx) == today]
