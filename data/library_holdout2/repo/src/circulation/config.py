"""Lending rules shared by the desk, kiosk and online account."""
from decimal import Decimal

MAX_LOANS = 8
LOAN_PERIOD_DAYS = 21
MAX_RENEWALS = 2

FINE_PER_DAY = Decimal("0.25")
FINE_CAP_PER_ITEM = Decimal("10.00")
BORROWING_BLOCK_THRESHOLD = Decimal("15.00")

HOLD_PICKUP_DAYS = 7
REMINDER_DAYS_BEFORE_DUE = 2

PIN_ATTEMPTS_BEFORE_LOCK = 5
PIN_LOCK_MINUTES = 30

HISTORY_RETENTION_DAYS = 30
