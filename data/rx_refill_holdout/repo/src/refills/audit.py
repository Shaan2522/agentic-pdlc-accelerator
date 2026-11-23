"""Append-only record of refill decisions."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone


@dataclass(frozen=True)
class AuditEntry:
    rx_number: str
    actor: str
    outcome: str
    at: datetime


@dataclass
class AuditTrail:
    entries: list[AuditEntry] = field(default_factory=list)

    def record(self, rx_number: str, actor: str, outcome: str) -> AuditEntry:
        entry = AuditEntry(rx_number, actor, outcome, datetime.now(timezone.utc))
        self.entries.append(entry)
        return entry
