from datetime import date

from refills.models import Prescription
from refills.reminders import due_reminders


def test_reminder_sent_seven_days_before_supply_end():
    rx = Prescription("RX-310077", date(1965, 1, 20), "Synthetic-tablet 50 mg", days_supply=30,
                      last_filled_on=date(2026, 11, 1), refills_remaining=1, expires_on=date(2027, 5, 1))
    assert due_reminders([rx], date(2026, 11, 24)) == [rx]
    assert due_reminders([rx], date(2026, 11, 23)) == []
