"""Reading-history retention."""
from dataclasses import dataclass
from datetime import date

from circulation import config


@dataclass
class HistoryEntry:
    member_id: str
    title_id: str
    returned_on: date


def purge(entries: list[HistoryEntry], opted_in: set[str], today: date) -> list[HistoryEntry]:
    """Keep entries younger than the retention window, or belonging to members who opted in."""
    return [e for e in entries
            if e.member_id in opted_in or (today - e.returned_on).days < config.HISTORY_RETENTION_DAYS]
