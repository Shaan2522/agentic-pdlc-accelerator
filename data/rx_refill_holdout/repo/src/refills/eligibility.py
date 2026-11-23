"""Decides whether a refill request may go ahead."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from refills import config
from refills.models import Prescription, RefillRequest


@dataclass(frozen=True)
class Decision:
    accepted: bool
    reason: str | None = None
    message: str = ""


def earliest_request_date(rx: Prescription):
    return rx.supply_ends_on - timedelta(days=config.EARLY_REFILL_WINDOW_DAYS)


def check_eligibility(rx: Prescription, request: RefillRequest) -> Decision:
    if request.date_of_birth != rx.patient_dob:
        return Decision(False, "identity-mismatch", "The date of birth does not match our records.")
    if request.requested_on >= rx.expires_on:
        return Decision(False, "expired",
                        f"This prescription expired on {rx.expires_on.isoformat()}. Please contact your prescriber.")
    if rx.refills_remaining <= 0:
        return Decision(False, "no-refills", "There are no refills left on this prescription.")
    earliest = earliest_request_date(rx)
    if request.requested_on < earliest:
        return Decision(False, "too-early",
                        f"It is too early to refill this prescription. You can request it from {earliest.isoformat()}.")
    return Decision(True)
