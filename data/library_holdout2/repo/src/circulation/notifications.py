"""Member e-mail notices. Messages are queued; a separate mailer sends them."""
from dataclasses import dataclass, field
from datetime import date, timedelta

from circulation import config


@dataclass
class Outbox:
    messages: list[dict] = field(default_factory=list)

    def hold_ready(self, member_id: str, title_id: str, collect_by: date) -> None:
        self.messages.append({"kind": "hold-ready", "member": member_id, "title": title_id,
                              "collect_by": collect_by.isoformat()})

    def queue_due_reminders(self, loans, today: date) -> int:
        target = today + timedelta(days=config.REMINDER_DAYS_BEFORE_DUE)
        count = 0
        for loan in loans:
            if loan.due_date == target:
                self.messages.append({"kind": "due-reminder", "member": loan.member_id,
                                      "barcode": loan.barcode, "due": loan.due_date.isoformat()})
                count += 1
        return count
