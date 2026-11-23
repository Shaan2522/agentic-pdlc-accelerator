"""Domain records shared by the refill modules."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta


@dataclass
class Prescription:
    rx_number: str
    patient_dob: date
    medication: str
    days_supply: int
    last_filled_on: date
    refills_remaining: int
    expires_on: date
    controlled: bool = False

    @property
    def supply_ends_on(self) -> date:
        return self.last_filled_on + timedelta(days=self.days_supply)


@dataclass
class RefillRequest:
    rx_number: str
    date_of_birth: date
    requested_on: date


@dataclass
class Order:
    order_id: str
    rx_number: str
    controlled: bool
    status: str = "new"            # new | in-preparation | pharmacist-review | ready | collected | returned
    ready_on: date | None = None
    signed_off_by: str | None = None
