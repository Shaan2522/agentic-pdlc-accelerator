from datetime import date, datetime

import pytest

from circulation.auth import Authenticator
from circulation.holds import HoldQueue

TITLE = "T-0500"
ITEM = "31001000000092"
CARD = "29990000001234"


def test_valid_card_and_pin_signs_in():
    # AC-201-01
    auth = Authenticator({CARD: "4821"})
    assert auth.sign_in(CARD, "4821", datetime(2026, 3, 2, 9, 0))


def test_returned_item_goes_to_first_in_queue():
    """The earliest waiting member gets the returned copy, not the latest."""
    queue = HoldQueue()
    queue.place("M-0202", TITLE, datetime(2026, 3, 3, 12, 0))
    queue.place("M-0201", TITLE, datetime(2026, 3, 1, 8, 30))
    assigned = queue.item_returned(ITEM, TITLE, date(2026, 3, 10))
    assert assigned.member_id == "M-0201"


@pytest.mark.verifies("AC-207-02")
def test_uncollected_hold_passes_to_next_member():
    queue = HoldQueue()
    queue.place("M-0201", TITLE, datetime(2026, 3, 1, 8, 30))
    queue.place("M-0202", TITLE, datetime(2026, 3, 3, 12, 0))
    queue.item_returned(ITEM, TITLE, date(2026, 3, 10))
    assert queue.expire_uncollected(date(2026, 3, 17)) == []
    passed_on = queue.expire_uncollected(date(2026, 3, 18))
    assert [h.member_id for h in passed_on] == ["M-0202"]
