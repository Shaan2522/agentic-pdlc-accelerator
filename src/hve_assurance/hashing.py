"""Canonical content hashing.

The requirement hash covers ONLY the statement and its acceptance criteria (id + text),
whitespace-normalized, serialized as sorted-key compact JSON in UTF-8. Status, timestamps,
confidence, approver, classification and all other metadata are excluded, so a metadata change
never makes an approval stale while any wording change always does (spec Feature 14).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable
from typing import Protocol

_WS = re.compile(r"\s+")


def norm_ws(text: str) -> str:
    return _WS.sub(" ", text).strip()


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_hash(data: bytes) -> str:
    """Hash of raw artifact bytes (used for ingested files)."""
    return "sha256:" + sha256_hex(data)


class _ACLike(Protocol):
    id: str
    text: str


def requirement_canonical(statement: str, criteria: Iterable[_ACLike]) -> bytes:
    canonical = {
        "statement": norm_ws(statement),
        "acceptance_criteria": sorted(
            ({"id": ac.id, "text": norm_ws(ac.text)} for ac in criteria),
            key=lambda a: a["id"],
        ),
    }
    return json.dumps(canonical, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def requirement_hash(statement: str, criteria: Iterable[_ACLike]) -> str:
    return "sha256:" + sha256_hex(requirement_canonical(statement, criteria))


def hash_requirement_version(rv) -> str:  # rv: models.RequirementVersion
    return requirement_hash(rv.statement, rv.acceptance_criteria)
