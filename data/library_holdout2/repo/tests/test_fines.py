from datetime import date
from decimal import Decimal

import pytest

from circulation.fines import overdue_fine
from circulation.library_calendar import BranchCalendar
from circulation.loans import Member, checkout

ITEM = "31001000000100"
TODAY = date(2026, 3, 2)


def test_fine_accrues_per_overdue_day():
    """Verifies AC-205-01 - four days late costs 1.00."""
    assert overdue_fine(date(2026, 3, 23), date(2026, 3, 27)) == Decimal("1.00")


def test_fine_capped_per_item():
    """However late an item comes back, its fine stops growing at the cap."""
    assert overdue_fine(date(2026, 1, 5), date(2026, 9, 1)) == Decimal("10.00")


@pytest.mark.verifies("AC-206-01")
def test_member_over_threshold_cannot_borrow():
    m = Member("M-0101", fines_owed=Decimal("15.01"))
    assert not checkout(m, ITEM, "T-0100", TODAY, BranchCalendar()).ok


def test_member_owing_exactly_threshold_can_borrow():
    """Verifies AC-206-02: the block applies only above the threshold."""
    m = Member("M-0102", fines_owed=Decimal("15.00"))
    assert checkout(m, ITEM, "T-0100", TODAY, BranchCalendar()).ok
