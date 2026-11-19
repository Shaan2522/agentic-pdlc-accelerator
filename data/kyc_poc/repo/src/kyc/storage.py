"""Document storage with server-side encryption metadata (in-memory for the PoC)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from kyc import config


@dataclass
class StoredObject:
    key: str
    content: bytes
    encryption: str


@dataclass
class DocumentStore:
    objects: dict[str, StoredObject] = field(default_factory=dict)
    writes: list[str] = field(default_factory=list)

    def put(self, customer_ref: str, content: bytes) -> str:
        key = f"{customer_ref}/{hashlib.sha256(content).hexdigest()[:16]}"
        self.objects[key] = StoredObject(key, content, encryption=config.STORAGE_ENCRYPTION)
        self.writes.append(key)
        return key

    def delete(self, key: str) -> None:
        self.objects.pop(key, None)
