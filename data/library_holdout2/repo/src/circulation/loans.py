"""Checkout and renewal rules."""
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from circulation import config
from circulation.fines import is_blocked
from circulation.library_calendar import BranchCalendar


@dataclass
class Loan:
    barcode: str
    title_id: str
    member_id: str
    checkout_date: date
    due_date: date
    renewals: int = 0


@dataclass
class Member:
    member_id: str
    loans: list[Loan] = field(default_factory=list)
    fines_owed: Decimal = Decimal("0.00")


@dataclass
class Outcome:
    ok: bool
    message: str = ""
    loan: Loan | None = None


def barcode_is_valid(barcode: str) -> bool:
    """Item barcodes are 14 digits whose last digit is a Luhn check digit."""
    if len(barcode) != 14 or not barcode.isdigit():
        return False
    total = 0
    for i, ch in enumerate(reversed(barcode)):
        n = int(ch)
        if i % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def checkout(member: Member, barcode: str, title_id: str, today: date, calendar: BranchCalendar) -> Outcome:
    if not barcode_is_valid(barcode):
        return Outcome(False, "This barcode could not be read. Please ask at the desk.")
    if is_blocked(member.fines_owed):
        return Outcome(False, "Borrowing is paused until your fines are reduced.")
    if len(member.loans) >= config.MAX_LOANS:
        return Outcome(False, f"You already have the maximum of {config.MAX_LOANS} items on loan.")
    due = calendar.next_opening_day(today + timedelta(days=config.LOAN_PERIOD_DAYS))
    loan = Loan(barcode, title_id, member.member_id, today, due)
    member.loans.append(loan)
    return Outcome(True, f"Due back on {due.isoformat()}.", loan)


def renew(member: Member, loan: Loan, holds, calendar: BranchCalendar) -> Outcome:
    if is_blocked(member.fines_owed):
        return Outcome(False, "Renewals are paused until your fines are reduced.", loan)
    if holds.has_waiting_hold(loan.title_id, exclude_member=member.member_id):
        return Outcome(False, "Another member is waiting for this title, so it cannot be renewed.", loan)
    if loan.renewals >= config.MAX_RENEWALS:
        return Outcome(False, f"This item has already been renewed {config.MAX_RENEWALS} times.", loan)
    loan.due_date = calendar.next_opening_day(loan.due_date + timedelta(days=config.LOAN_PERIOD_DAYS))
    loan.renewals += 1
    return Outcome(True, f"Renewed. Now due on {loan.due_date.isoformat()}.", loan)
