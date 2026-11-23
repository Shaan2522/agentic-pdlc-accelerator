"""Waiting lists for titles and the pickup shelf."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from circulation import config


@dataclass
class Hold:
    member_id: str
    title_id: str
    placed_at: datetime
    ready_on: date | None = None
    barcode: str | None = None
    lapsed: bool = False


class HoldQueue:
    def __init__(self, notifier=None):
        self.holds: list[Hold] = []
        self.notifier = notifier

    def place(self, member_id: str, title_id: str, placed_at: datetime) -> Hold:
        hold = Hold(member_id, title_id, placed_at)
        self.holds.append(hold)
        return hold

    def waiting(self, title_id: str) -> list[Hold]:
        active = [h for h in self.holds if h.title_id == title_id and not h.lapsed and h.ready_on is None]
        return sorted(active, key=lambda h: h.placed_at)

    def has_waiting_hold(self, title_id: str, exclude_member: str | None = None) -> bool:
        return any(h.member_id != exclude_member for h in self.waiting(title_id))

    def item_returned(self, barcode: str, title_id: str, today: date) -> Hold | None:
        queue = self.waiting(title_id)
        if not queue:
            return None
        first = queue[0]
        first.ready_on = today
        first.barcode = barcode
        if self.notifier is not None:
            self.notifier.hold_ready(first.member_id, title_id, today + timedelta(days=config.HOLD_PICKUP_DAYS))
        return first

    def expire_uncollected(self, today: date) -> list[Hold]:
        """Lapse holds left on the pickup shelf too long and pass the item on."""
        passed_on = []
        for hold in list(self.holds):
            if hold.ready_on is None or hold.lapsed:
                continue
            if (today - hold.ready_on).days > config.HOLD_PICKUP_DAYS:
                hold.lapsed = True
                nxt = self.item_returned(hold.barcode, hold.title_id, today)
                if nxt is not None:
                    passed_on.append(nxt)
        return passed_on
