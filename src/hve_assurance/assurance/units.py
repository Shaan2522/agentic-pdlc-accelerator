"""Unit and type normalization for deterministic consistency checks (plan item #8).

Sizes
* Text: "5 MB", "5MB", "5 mb", "5 MiB", "10 KB", "2 GB", "1048576 bytes".
* Code: integer literals and simple constant expressions such as ``5 * 1024 * 1024`` (safe AST eval;
  names, calls and attribute access are rejected).
* Convention: **MB = 2^20 bytes** (KB = 2^10, GB = 2^30), which matches typical code and the sample
  BRD glossary. Because "MB" is ambiguous, every text size also carries its decimal (10^6) reading;
  a value that matches only the other reading is reported as a *unit ambiguity*, not a contradiction.

File types
* ``pdf``, ``.PDF``, ``application/pdf`` and ``PDF format`` all normalize to ``pdf``;
  ``jpeg``/``image/jpeg`` -> ``jpg``, ``tif`` -> ``tiff``.
"""

from __future__ import annotations

import ast
import operator
import re
from dataclasses import dataclass

BINARY = {"b": 1, "byte": 1, "bytes": 1, "kb": 2**10, "kib": 2**10, "mb": 2**20, "mib": 2**20, "gb": 2**30, "gib": 2**30}
DECIMAL = {"b": 1, "byte": 1, "bytes": 1, "kb": 10**3, "kib": 2**10, "mb": 10**6, "mib": 2**20, "gb": 10**9, "gib": 2**30}
SIZE_TEXT = re.compile(r"(?<![\w.])(\d+(?:[.,]\d+)?)\s*(KiB|MiB|GiB|KB|MB|GB|bytes?)\b", re.I)
THRESHOLD = re.compile(
    r"\b(\d+(?:\.\d+)?)\s*(kib|mib|gib|kb|mb|gb|bytes?|ms|milliseconds?|s|secs?|seconds?|minutes?|mins?|hours?|days?|"
    r"years?|%|percent|requests?|users?|attempts?)\b", re.I)

MIME_TO_TYPE = {
    "application/pdf": "pdf", "image/jpeg": "jpg", "image/jpg": "jpg", "image/pjpeg": "jpg", "image/png": "png",
    "image/gif": "gif", "image/tiff": "tiff", "image/heic": "heic", "image/webp": "webp", "image/bmp": "bmp",
    "application/msword": "doc", "text/plain": "txt", "text/csv": "csv",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
}
ALIASES = {"jpeg": "jpg", "tif": "tiff"}
KNOWN_TYPES = frozenset(set(MIME_TO_TYPE.values()) | {"jpeg", "tif"})
MIME_RE = re.compile(r"\b(?:application|image|text)/[\w.+-]+", re.I)
TYPE_WORD_RE = re.compile(r"(?<![\w/])\.?([A-Za-z]{3,4})\b")


@dataclass(frozen=True)
class SizeValue:
    binary: int          # bytes under the MB = 2^20 convention
    decimal: int         # bytes under the MB = 10^6 reading
    raw: str

    @property
    def ambiguous(self) -> bool:
        return self.binary != self.decimal


def parse_size_text(text: str) -> list[SizeValue]:
    out = []
    for m in SIZE_TEXT.finditer(text):
        number = float(m.group(1).replace(",", "."))
        unit = m.group(2).lower()
        out.append(SizeValue(int(round(number * BINARY[unit])), int(round(number * DECIMAL[unit])), m.group(0)))
    return out


_OPS = {ast.Mult: operator.mul, ast.Add: operator.add, ast.Sub: operator.sub, ast.Pow: operator.pow,
        ast.FloorDiv: operator.floordiv, ast.Div: operator.truediv}


def eval_size_expr(expr: str) -> int | None:
    """Evaluate a numeric constant expression safely (``5 * 1024 * 1024`` -> 5242880)."""
    expr = expr.strip().rstrip(";").replace("_", "")
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError:
        return None

    def ev(node: ast.AST) -> float:
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            right = ev(node.right)
            if isinstance(node.op, ast.Pow) and right > 64:
                raise ValueError("exponent too large")
            return _OPS[type(node.op)](ev(node.left), right)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -ev(node.operand)
        raise ValueError("unsupported expression")

    try:
        value = ev(tree.body)
    except (ValueError, ZeroDivisionError, OverflowError):
        return None
    return int(value) if float(value).is_integer() else None


def normalize_type(token: str) -> str | None:
    t = token.strip().strip("'\"").lower()
    if "/" in t:
        return MIME_TO_TYPE.get(t)
    t = t.lstrip(".")
    t = ALIASES.get(t, t)
    return t if t in KNOWN_TYPES else None


def types_in_text(text: str) -> frozenset[str]:
    """File types mentioned in free text or a code value (MIME types, extensions, format names)."""
    found = {MIME_TO_TYPE[m.lower()] for m in MIME_RE.findall(text) if m.lower() in MIME_TO_TYPE}
    stripped = MIME_RE.sub(" ", text)
    for word in TYPE_WORD_RE.findall(stripped):
        t = normalize_type(word)
        if t:
            found.add(t)
    return frozenset(found)


def has_threshold(text: str) -> bool:
    return bool(THRESHOLD.search(text))


def human_size(n: int) -> str:
    if n >= 2**20 and n % 2**20 == 0:
        return f"{n // 2**20} MB"
    if n >= 10**6 and n % 10**6 == 0:
        return f"{n // 10**6} MB (decimal, {n:,} bytes)"
    if n >= 2**10 and n % 2**10 == 0:
        return f"{n // 2**10} KB"
    return f"{n:,} bytes"
