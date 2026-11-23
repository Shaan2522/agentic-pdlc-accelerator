"""Overdue fines and the borrowing block."""
from datetime import date
from decimal import Decimal

from circulation import config


def overdue_fine(due: date, returned: date) -> Decimal:
    days_late = (returned - due).days
    if days_late <= 0:
        return Decimal("0.00")
    return min(config.FINE_PER_DAY * days_late, config.FINE_CAP_PER_ITEM).quantize(Decimal("0.01"))


def is_blocked(balance: Decimal) -> bool:
    """A member is blocked from borrowing while their unpaid balance is over the threshold."""
    return balance >= config.BORROWING_BLOCK_THRESHOLD
