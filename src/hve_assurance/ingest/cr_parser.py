"""Change-request document parser (spec Feature 12).

Format (Markdown):
* a metadata table (or ``Field: value`` bullets) with Change request, Requirement, Requestor, Date, Category;
* ``## Reason``, ``## New statement``, ``## Acceptance criteria changes`` (``- **AC-ID**: text``;
  ``- **AC-ID**: removed`` deletes a criterion), ``## Open questions`` (bullets).

Missing required values are never invented: they are left empty and reported as warnings.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from hve_assurance.hashing import file_hash
from hve_assurance.ids import EXPLICIT_AC_ID, EXPLICIT_REQ_ID
from hve_assurance.ingest.brd_parser import parse_markdown
from hve_assurance.ingest.hve_parser import bullets, sections

TABLE_ROW = re.compile(r"^\|\s*([^|]+?)\s*\|\s*([^|]*?)\s*\|\s*$", re.M)
AC_LINE = re.compile(r"^\W*(" + EXPLICIT_AC_ID.pattern.strip("\\b") + r")\W*[:\-–]\s*(.+)$")
REMOVED = re.compile(r"^(removed|delete[d]?|withdrawn)\.?$", re.I)


@dataclass
class ParsedChangeRequest:
    cr_id: str | None
    requirement_id: str | None
    path: str
    text: str
    content_hash: str
    requestor: str | None = None
    date: str | None = None
    category: str | None = None
    reason: str | None = None
    new_statement: str | None = None
    new_statement_lines: tuple[int, int] | None = None
    ac_changes: dict[str, str | None] = field(default_factory=dict)     # id -> new text, None = removed
    open_questions: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("**", "")).strip()


def parse_change_request(path: Path, root: Path | None = None) -> ParsedChangeRequest:
    text = path.read_text(encoding="utf-8")
    rel = path.relative_to(root).as_posix() if root else path.name
    meta = {k.strip().lower(): v.strip() for k, v in TABLE_ROW.findall(text) if not set(k) <= {"-", " "}}
    secs = sections(text)

    cr_id = meta.get("change request") or (re.search(r"^#\s+Change Request:\s*(\S+)", text, re.M) or [None, None])[1]
    req = meta.get("requirement")
    req_id = req if req and EXPLICIT_REQ_ID.fullmatch(req) else None
    pcr = ParsedChangeRequest(cr_id=cr_id, requirement_id=req_id, path=rel, text=text,
                              content_hash=file_hash(text.encode("utf-8")), requestor=meta.get("requestor"),
                              date=meta.get("date"), category=(meta.get("category") or "").lower() or None)

    reason = _clean(secs.get("Reason", ""))
    pcr.reason = reason or None
    doc = parse_markdown(text, rel)
    stmt_blocks = [b for b in doc.blocks if b.section == "New statement" and b.kind == "paragraph"]
    if stmt_blocks:
        pcr.new_statement = _clean(stmt_blocks[0].text)
        pcr.new_statement_lines = (stmt_blocks[0].line_start, stmt_blocks[0].line_end)

    for item in bullets(secs.get("Acceptance criteria changes", "")):
        m = AC_LINE.match(item.replace("**", ""))
        if m:
            body = _clean(m.group(2))
            pcr.ac_changes[m.group(1)] = None if REMOVED.match(body) else body
    pcr.open_questions = [_clean(q) for q in bullets(secs.get("Open questions", "")) if _clean(q)]

    for label, value in (("Change request ID", pcr.cr_id), ("Requirement ID", pcr.requirement_id),
                         ("New statement", pcr.new_statement), ("Reason", pcr.reason)):
        if not value:
            pcr.warnings.append(f"{rel}: missing {label}")
    return pcr


def discover_change_requests(dataset: Path) -> list[Path]:
    d = dataset / "change_requests"
    return sorted(d.glob("*.md")) if d.exists() else []
