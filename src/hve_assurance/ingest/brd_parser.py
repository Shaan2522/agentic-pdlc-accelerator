"""Markdown / plain-text BRD parser (spec Feature 1/2).

Splits a document into heading sections and content blocks (paragraphs, list items, tables,
blockquotes), each with its original 1-based line span, so every extracted requirement can point
back to its source passage.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from hve_assurance.hashing import file_hash

HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.*)$")


@dataclass(frozen=True)
class Section:
    title: str
    level: int
    line_start: int
    line_end: int
    path: tuple[str, ...]


@dataclass
class Block:
    kind: str                    # paragraph | list_item | table | quote
    text: str
    line_start: int
    line_end: int
    section: str | None
    section_path: tuple[str, ...] = ()


@dataclass
class BRDDocument:
    path: str                    # dataset-relative POSIX path, used in source pointers and IDs
    text: str
    content_hash: str
    sections: list[Section] = field(default_factory=list)
    blocks: list[Block] = field(default_factory=list)

    def section_at(self, line: int) -> Section | None:
        """Innermost section whose span contains ``line``."""
        best = None
        for s in self.sections:
            if s.line_start <= line <= s.line_end and (best is None or s.line_start >= best.line_start):
                best = s
        return best

    def blocks_in(self, section_title: str) -> list[Block]:
        return [b for b in self.blocks if b.section == section_title]


def parse_markdown(text: str, document: str) -> BRDDocument:
    lines = text.splitlines()
    headings: list[tuple[int, int, str, tuple[str, ...]]] = []  # (line, level, title, path)
    blocks: list[Block] = []
    stack: list[tuple[int, str]] = []
    cur: Block | None = None

    def flush() -> None:
        nonlocal cur
        if cur is not None:
            cur.text = cur.text.strip()
            blocks.append(cur)
            cur = None

    def start(kind: str, content: str, line_no: int) -> None:
        nonlocal cur
        flush()
        cur = Block(kind, content, line_no, line_no,
                    stack[-1][1] if stack else None, tuple(t for _, t in stack))

    for i, raw in enumerate(lines, 1):
        line = raw.rstrip()
        stripped = line.strip()
        m = HEADING.match(line)
        if m:
            flush()
            level, title = len(m.group(1)), m.group(2).strip()
            while stack and stack[-1][0] >= level:
                stack.pop()
            stack.append((level, title))
            headings.append((i, level, title, tuple(t for _, t in stack)))
            continue
        if not stripped:
            flush()
            continue
        if stripped.startswith("|"):
            kind, content = "table", stripped
        elif stripped.startswith(">"):
            kind, content = "quote", stripped.lstrip("> ").strip()
        elif (lm := LIST_ITEM.match(line)) is not None:
            start("list_item", lm.group(1), i)
            continue
        else:
            kind, content = "paragraph", stripped

        if cur is not None and (cur.kind == kind or (cur.kind == "list_item" and kind == "paragraph")):
            cur.text += ("\n" if kind == "table" else " ") + content
            cur.line_end = i
        else:
            start(kind, content, i)
    flush()

    sections: list[Section] = []
    for idx, (line_no, level, title, path) in enumerate(headings):
        end = len(lines)
        for nxt_line, nxt_level, _, _ in headings[idx + 1:]:
            if nxt_level <= level:
                end = nxt_line - 1
                break
        sections.append(Section(title, level, line_no, end, path))

    return BRDDocument(document, text, file_hash(text.encode("utf-8")), sections, blocks)


def parse_brd(path: Path, root: Path | None = None) -> BRDDocument:
    text = path.read_text(encoding="utf-8")
    rel = path.relative_to(root).as_posix() if root else path.name
    return parse_markdown(text, rel)
