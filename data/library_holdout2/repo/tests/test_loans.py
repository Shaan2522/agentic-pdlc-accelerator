from datetime import date, datetime

import pytest

from circulation.holds import HoldQueue
from circulation.library_calendar import BranchCalendar
from circulation.loans import Loan, Member, barcode_is_valid, checkout, renew

SUNDAY = 6
MONDAY_2_MARCH = date(2026, 3, 2)
ITEM = "31001000000019"
OTHER_ITEMS = ["31001000000027", "31001000000035", "31001000000043", "31001000000050",
               "31001000000068", "31001000000076", "31001000000084", "31001000000092"]


def calendar(closures=()):
    return BranchCalendar(closures=set(closures), closed_weekdays={SUNDAY})


def member_with(n_loans: int) -> Member:
    m = Member("M-0001")
    for barcode in OTHER_ITEMS[:n_loans]:
        m.loans.append(Loan(barcode, f"T-{barcode[-4:]}", m.member_id, MONDAY_2_MARCH, date(2026, 3, 23)))
    return m


def test_member_below_limit_can_borrow():
    """Verifies AC-202-01: one more checkout is allowed with seven items already out."""
    m = member_with(7)
    assert checkout(m, ITEM, "T-0001", MONDAY_2_MARCH, calendar()).ok
    assert len(m.loans) == 8


def test_member_at_limit_is_refused():
    m = member_with(8)
    outcome = checkout(m, ITEM, "T-0001", MONDAY_2_MARCH, calendar())
    assert not outcome.ok
    assert len(m.loans) == 8


def test_limit_refusal_message_mentions_limit():
    # covers AC-202-03
    outcome = checkout(member_with(8), ITEM, "T-0001", MONDAY_2_MARCH, calendar())
    assert "8" in outcome.message


def test_due_date_is_loan_period_after_checkout():
    """Checking out on 2 March gives a due date of 23 March."""
    outcome = checkout(Member("M-0002"), ITEM, "T-0001", MONDAY_2_MARCH, calendar())
    assert outcome.loan.due_date == date(2026, 3, 23)


@pytest.mark.verifies("AC-203-02")
def test_due_date_on_closure_day_moves_to_next_opening_day():
    outcome = checkout(Member("M-0003"), ITEM, "T-0001", MONDAY_2_MARCH, calendar({date(2026, 3, 23)}))
    assert outcome.loan.due_date == date(2026, 3, 24)


def test_renewal_extends_due_date():
    """Verifies AC-204-01."""
    m = Member("M-0004")
    loan = checkout(m, ITEM, "T-0001", MONDAY_2_MARCH, calendar()).loan
    outcome = renew(m, loan, HoldQueue(), calendar())
    assert outcome.ok
    assert loan.due_date == date(2026, 4, 13)


def test_third_renewal_refused():
    """Two renewals are allowed; the next one is not."""
    m = Member("M-0005")
    loan = checkout(m, ITEM, "T-0001", MONDAY_2_MARCH, calendar()).loan
    holds = HoldQueue()
    assert renew(m, loan, holds, calendar()).ok
    assert renew(m, loan, holds, calendar()).ok
    third = renew(m, loan, holds, calendar())
    assert not third.ok
    assert loan.renewals == 2


@pytest.mark.verifies("AC-204-03")
def test_item_with_waiting_hold_cannot_be_renewed():
    m = Member("M-0006")
    loan = checkout(m, ITEM, "T-0001", MONDAY_2_MARCH, calendar()).loan
    holds = HoldQueue()
    holds.place("M-0099", "T-0001", datetime(2026, 3, 5, 10, 0))
    outcome = renew(m, loan, holds, calendar())
    assert not outcome.ok
    assert loan.due_date == date(2026, 3, 23)


def test_item_barcode_check_digit_validated():
    """A mistyped barcode (wrong check digit) is refused before any loan is created."""
    assert barcode_is_valid(ITEM)
    assert not barcode_is_valid("31001000000018")
    m = Member("M-0007")
    assert not checkout(m, "31001000000018", "T-0001", MONDAY_2_MARCH, calendar()).ok
    assert m.loans == []
