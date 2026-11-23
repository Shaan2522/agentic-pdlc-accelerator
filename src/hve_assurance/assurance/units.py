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


# ------------------------------------------------------------------------------------------- durations
# Calendar units only (business/working days are a different unit and are never equated with calendar days).
SECONDS = {"second": 1, "sec": 1, "minute": 60, "min": 60, "hour": 3600, "hr": 3600, "day": 86400,
           "week": 7 * 86400, "year": 365 * 86400}
NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
                "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
                "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40,
                "forty-five": 45, "sixty": 60, "ninety": 90}
_NUM = r"\d+(?:\.\d+)?|" + "|".join(sorted(NUMBER_WORDS, key=len, reverse=True))
DURATION_TEXT = re.compile(
    rf"(?<![\w.-])({_NUM})(?:\s+|-)(?:(business|working)\s+|calendar\s+)?"
    r"(seconds?|secs?|minutes?|mins?|hours?|hrs?|days?|weeks?|years?)\b", re.I)
ISO_DURATION = re.compile(r"\bP(?:(\d+)Y)?(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?\b")
NAME_UNITS = {"ms", "millis", "milliseconds", "second", "seconds", "sec", "secs", "minute", "minutes", "min", "mins",
              "hour", "hours", "hr", "hrs", "day", "days", "week", "weeks", "year", "years"}
TIMEDELTA = re.compile(r"timedelta\(\s*((?:\w+\s*=\s*[\d.]+\s*,?\s*)+)\)")


def name_tokens(name: str) -> list[str]:
    """``EARLY_WINDOW_DAYS`` / ``holdHours`` / ``x-retry-minutes`` -> lower-case word tokens."""
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name.strip())
    return [t.lower() for t in re.split(r"[^A-Za-z0-9]+", spaced) if t]


def _unit_seconds(unit: str) -> int | None:
    u = unit.lower().rstrip("s") if unit.lower() not in ("ms",) else "ms"
    if u in ("ms", "milli", "millisecond"):
        return None                                  # handled by callers (value / 1000)
    return SECONDS.get(u)


@dataclass(frozen=True)
class DurationValue:
    seconds: int
    raw: str
    business: bool = False      # business/working days: compared only with each other


def parse_duration_text(text: str) -> list[DurationValue]:
    """Durations in free text: "7 days", "seven days", "one week", "10-day", "48 hours", ISO 8601 "PT168H"."""
    out = []
    for mt in DURATION_TEXT.finditer(text):
        num = mt.group(1).lower()
        value = float(num) if num[0].isdigit() else NUMBER_WORDS[num]
        unit = _unit_seconds(mt.group(3))
        if unit:
            out.append(DurationValue(int(round(value * unit)), mt.group(0), business=bool(mt.group(2))))
    for mt in ISO_DURATION.finditer(text):
        parts = [int(g) if g else 0 for g in mt.groups()]
        if not any(parts):
            continue
        y, w, d, h, mi, s = parts
        out.append(DurationValue(y * SECONDS["year"] + w * SECONDS["week"] + d * 86400 + h * 3600 + mi * 60 + s,
                                 mt.group(0)))
    return out


def duration_from_constant(name: str, value: str) -> int | None:
    """Seconds for a constant whose name carries the unit (``HOLD_DAYS = 10``, ``TIMEOUT_MS = 30000``)
    or whose value is a ``timedelta(...)``/ISO 8601 duration."""
    td = TIMEDELTA.search(value)
    if td:
        total = 0.0
        for k, v in re.findall(r"(\w+)\s*=\s*([\d.]+)", td.group(1)):
            unit = _unit_seconds(k)
            if unit is None:
                return None
            total += float(v) * unit
        return int(round(total))
    iso = [d for d in parse_duration_text(value.strip("'\"")) if d.raw.startswith("P")]
    if iso:
        return iso[0].seconds
    parts = name_tokens(name)
    if not parts or parts[-1] not in NAME_UNITS:
        return None
    n = eval_size_expr(value)
    if n is None:
        return None
    unit = parts[-1]
    if unit.startswith(("ms", "milli")):
        return n // 1000 if n % 1000 == 0 else None
    sec = _unit_seconds(unit)
    return n * sec if sec else None


def human_duration(seconds: int) -> str:
    for name, size in (("week", 7 * 86400), ("day", 86400), ("hour", 3600), ("minute", 60)):
        if seconds >= size and seconds % size == 0 and not (name == "week" and seconds // size > 8):
            n = seconds // size
            return f"{n} {name}{'s' if n != 1 else ''}"
    return f"{seconds} seconds"


def duration_text_patterns(seconds: int) -> list[str]:
    """Regexes for the ways a duration is commonly written: "7 days", "seven days", "7-day", "one week",
    "168 hours", ISO 8601 ("P7D", "PT168H")."""
    words = {v: k for k, v in NUMBER_WORDS.items()}
    pats = []
    for unit, size in (("year", SECONDS["year"]), ("week", 7 * 86400), ("day", 86400), ("hour", 3600),
                       ("minute", 60), ("second", 1)):
        if seconds % size or seconds // size > 10_000:
            continue
        n = seconds // size
        forms = [str(n)] + ([words[n]] if n in words else []) + (["a", "an"] if n == 1 and unit != "hour" else [])
        alt = "|".join(re.escape(f) for f in forms)
        pats.append(rf"(?i)(?<![\w.]){'(?:' + alt + ')'}(?:\s+|-)(?:calendar\s+)?{unit}s?\b")
        letter = {"year": "Y", "week": "W", "day": "D"}.get(unit)
        if letter:
            pats.append(rf"\bP{n}{letter}\b")
        elif unit in ("hour", "minute", "second"):
            pats.append(rf"\bPT{n}{unit[0].upper()}\b")
    return pats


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
