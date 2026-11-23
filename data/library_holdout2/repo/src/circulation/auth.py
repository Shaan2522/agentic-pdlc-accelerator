"""Online sign-in with card number and PIN."""
import hashlib
from datetime import datetime, timedelta

from circulation import config


def _digest(pin: str) -> str:
    return hashlib.sha256(pin.encode("utf-8")).hexdigest()


class Authenticator:
    def __init__(self, pins: dict[str, str]):
        self._pin_digests = {card: _digest(pin) for card, pin in pins.items()}
        self._failures: dict[str, int] = {}
        self._locked_until: dict[str, datetime] = {}

    def sign_in(self, card_number: str, pin: str, now: datetime) -> bool:
        locked = self._locked_until.get(card_number)
        if locked is not None and now < locked:
            return False
        if self._pin_digests.get(card_number) == _digest(pin):
            self._failures[card_number] = 0
            return True
        self._failures[card_number] = self._failures.get(card_number, 0) + 1
        if self._failures[card_number] >= config.PIN_ATTEMPTS_BEFORE_LOCK:
            self._locked_until[card_number] = now + timedelta(minutes=config.PIN_LOCK_MINUTES)
            self._failures[card_number] = 0
        return False
