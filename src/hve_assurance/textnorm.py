"""Text normalization for source-quote validation (spec Feature 2).

Both the source document and an extracted quote are normalized the same way:
smart quotes/dashes -> ASCII, markdown emphasis markers dropped, wrapped lines joined,
whitespace collapsed, casefolded. A per-character map from normalized text back to original line
numbers lets a match be reported as an original ``line_start``-``line_end`` span.
"""

from __future__ import annotations

from dataclasses import dataclass

_TRANSLATE = {
    "‘": "'", "’": "'", "‚": "'", "‛": "'",
    "“": '"', "”": '"', "„": '"', "‟": '"',
    "–": "-", "—": "-", "−": "-",
    " ": " ", " ": " ", " ": " ",
    "≤": "<=", "≥": ">=", "…": "...",
}
_DROP = {"*", "`"}


@dataclass(frozen=True)
class NormalizedText:
    text: str
    line_of: tuple[int, ...]   # line_of[i] = 1-based original line of normalized char i


def normalize_with_map(source: str) -> NormalizedText:
    out: list[str] = []
    lines: list[int] = []
    line = 1
    pending_space = False
    for ch in source:
        if ch == "\n":
            line += 1
            pending_space = True
            continue
        if ch in _DROP:
            continue
        rep = _TRANSLATE.get(ch, ch)
        if rep.isspace():
            pending_space = True
            continue
        if pending_space and out:
            out.append(" ")
            lines.append(line)
        pending_space = False
        for c in rep.casefold():
            out.append(c)
            lines.append(line)
    return NormalizedText("".join(out), tuple(lines))


def normalize(text: str) -> str:
    return normalize_with_map(text).text


def find_quote(source: str, quote: str) -> tuple[int, int] | None:
    """Return the original (line_start, line_end) of ``quote`` in ``source`` after normalization."""
    q = normalize(quote).strip(" .;:")
    if not q:
        return None
    ns = normalize_with_map(source)
    idx = ns.text.find(q)
    if idx < 0:
        return None
    return ns.line_of[idx], ns.line_of[idx + len(q) - 1]
