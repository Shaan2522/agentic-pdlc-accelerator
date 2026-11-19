"""Deterministic identifiers.

Requirements with an explicit ID in the source keep it. Derived / AI-proposed items get an ID from a
hash of their source pointer (document + section path + line span) - never from extraction order -
so re-running extraction yields the same IDs.
"""

from __future__ import annotations

import hashlib
import re

EXPLICIT_REQ_ID = re.compile(r"\bREQ-\d{2,4}\b")
EXPLICIT_AC_ID = re.compile(r"\bAC-\d{2,4}-\d{2}\b")


def _h8(*parts: object) -> str:
    raw = "|".join("" if p is None else str(p) for p in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:8]


def pointer_key(document: str, section: str | None, line_start: int | None, line_end: int | None) -> str:
    doc = document.replace("\\", "/")
    return f"{doc}|{section or ''}|{line_start or 0}-{line_end or 0}"


def derived_requirement_id(document: str, section: str | None, line_start: int | None, line_end: int | None) -> str:
    return f"REQ-X-{_h8(pointer_key(document, section, line_start, line_end))}"


def ai_proposed_requirement_id(document: str, section: str | None, statement: str) -> str:
    """AI-proposed items have no line span; key on doc + section + normalized statement instead."""
    norm = re.sub(r"\s+", " ", statement).strip().casefold()
    return f"REQ-X-{_h8(document.replace(chr(92), '/'), section or '', 'ai', norm)}"


def finding_id(prefix: str, *parts: object) -> str:
    return f"{prefix}-{_h8(*parts)}"


def generated_ac_id(requirement_id: str, discriminator: str) -> str:
    """Generated acceptance criterion ID: stable for the same requirement + discriminator text/pointer."""
    return f"AC-{requirement_id}-G{_h8(requirement_id, discriminator)}"


def numeric_part(requirement_id: str) -> str | None:
    m = re.search(r"REQ-(\d+)", requirement_id)
    return m.group(1) if m else None
