from datetime import date, timedelta

import pytest

from refills.eligibility import check_eligibility
from refills.models import Prescription, RefillRequest

DOB = date(1958, 3, 14)
SUPPLY_END = date(2026, 10, 31)          # filled 2026-10-01 with 30 days' supply


def _rx(**overrides):
    values = dict(rx_number="RX-700112", patient_dob=DOB, medication="Synthetic-statin 20 mg",
                  days_supply=30, last_filled_on=date(2026, 10, 1), refills_remaining=3,
                  expires_on=date(2027, 6, 30))
    values.update(overrides)
    return Prescription(**values)


def _request(requested_on=SUPPLY_END - timedelta(days=3), dob=DOB):
    return RefillRequest("RX-700112", dob, requested_on)


def test_matching_dob_accepted():
    """Verifies AC-101-01: a matching date of birth lets the request through."""
    assert check_eligibility(_rx(), _request()).accepted


def test_wrong_dob_rejected():
    decision = check_eligibility(_rx(), _request(dob=date(1958, 3, 15)))
    assert not decision.accepted
    assert decision.reason == "identity-mismatch"


@pytest.mark.verifies("AC-102-01")
def test_no_refills_remaining_rejected():
    decision = check_eligibility(_rx(refills_remaining=0), _request())
    assert not decision.accepted
    assert decision.reason == "no-refills"


def test_request_exactly_seven_days_before_supply_end_accepted():
    assert check_eligibility(_rx(), _request(SUPPLY_END - timedelta(days=7))).accepted


def test_request_eight_days_early_rejected():
    # AC-103-02
    decision = check_eligibility(_rx(), _request(SUPPLY_END - timedelta(days=8)))
    assert not decision.accepted
    assert decision.reason == "too-early"


def test_early_rejection_names_earliest_date():
    """Verifies AC-103-03.

    The refusal must tell the patient when they can come back.
    """
    decision = check_eligibility(_rx(), _request(SUPPLY_END - timedelta(days=12)))
    assert decision.reason == "too-early"
    assert "2026-10-24" in decision.message


def test_expired_prescription_rejected():
    """Verifies AC-109-01."""
    rx = _rx(expires_on=date(2026, 10, 27))
    decision = check_eligibility(rx, _request(date(2026, 10, 28)))
    assert not decision.accepted
    assert decision.reason == "expired"


def test_request_on_expiry_date_accepted():
    """A prescription is still valid on the last day printed on it."""
    rx = _rx(expires_on=date(2026, 10, 28))
    decision = check_eligibility(rx, _request(date(2026, 10, 28)))
    assert decision.accepted, decision.message
