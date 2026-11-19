"""Audit trail for upload attempts."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timezone


@dataclass(frozen=True)
class AuditEvent:
    customer_ref: str
    timestamp: str
    file_hash: str
    outcome: str


@dataclass
class AuditLog:
    events: list[AuditEvent] = field(default_factory=list)

    def record(self, customer_ref: str, content: bytes, outcome: str) -> AuditEvent:
        event = AuditEvent(customer_ref, datetime.now(timezone.utc).isoformat(),
                           hashlib.sha256(content).hexdigest(), outcome)
        self.events.append(event)
        return event
