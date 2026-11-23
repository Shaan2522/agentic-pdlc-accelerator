"""Deterministic cross-artifact consistency checks (spec Feature 11: file size, file type and durations).

Durations ("7 days", "one week", ``HOLD_DAYS = 10``, ``PT168H``) are compared in seconds. Durations are
everywhere, so an artifact value is compared only with the ONE requirement it is about: the one whose
statement shares the most context words with the constant/key name (at least 1) or the free text around
it (at least 2). Ties are skipped, never guessed. Business/working days are never equated with calendar days.

Constraints are extracted from:
* requirement statements (current versions);
* code constants whose names describe a size limit or allowed types (Python and JS/TS);
* OpenAPI / YAML / JSON documents: ``x-max-size`` / ``maxLength`` on binary fields, size phrases in
  their ``description``, and ``encoding.*.contentType``;
* HTML/JSX ``accept=`` attributes.

Scope rule (keeps precision high): when exactly one current requirement states a constraint of a given
kind, every artifact declaring that kind is compared with it. When several requirements do, each is
compared only with artifacts linked to it (files of the HVE tasks that address it).

Findings: ``contradiction`` (high) when values differ under every unit reading; ``unit-ambiguity`` (low)
when a size only matches under the other MB convention.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from hve_assurance.assurance.units import (
    NUMBER_WORDS,
    duration_from_constant,
    eval_size_expr,
    human_duration,
    human_size,
    name_tokens,
    parse_duration_text,
    parse_size_text,
    types_in_text,
)
from hve_assurance.graph import mapping as m
from hve_assurance.ids import finding_id
from hve_assurance.ingest.code_scanner import RepoScan
from hve_assurance.models import Finding, LinkStatus, RequirementVersion, Severity, TraceLink

SIZE_NAME = re.compile(r"(max|limit).*(size|bytes)|(size|bytes).*(max|limit)", re.I)
TYPE_NAME = re.compile(r"mime|content_?types?|types|extensions|accept|formats", re.I)
ACCEPT_ATTR = re.compile(r"""accept\s*=\s*["']([^"']+)["']""", re.I)
STRUCTURED_EXT = {".yaml", ".yml", ".json"}
MARKUP_EXT = {".html", ".htm", ".jsx", ".tsx", ".vue", ".svelte"}

SIZE, TYPES, DURATION = "max-size", "file-types", "duration"

# Words that never identify what a duration is about (units, numbers, filler).
_CONTEXT_STOP = frozenset("""a an the of to for in on at by or and is are be been must shall should will may can
not no any each every than then more less after before within from with without per its it this that which who
when where until day days week weeks hour hours minute minutes second seconds year years calendar max min
maximum minimum limit value x description system user""".split())


def _stem(word: str) -> str:
    w = word.lower()
    for suffix in ("iest", "ier", "ies", "ing", "ed", "es", "ly", "s", "y"):
        if len(w) > len(suffix) + 2 and w.endswith(suffix):
            return w[: -len(suffix)]
    return w


def context_tokens(*texts: str) -> frozenset[str]:
    """Content-word stems that say what a value is about (``EARLY_REFILL_WINDOW_DAYS`` -> early/refill/window)."""
    words = []
    for t in texts:
        words += name_tokens(t)
    return frozenset(_stem(w) for w in words if len(w) > 2 and not w.isdigit() and w not in _CONTEXT_STOP
                     and w not in NUMBER_WORDS)


@dataclass(frozen=True)
class Constraint:
    kind: str                         # max-size | file-types | duration
    artifact: str                     # repo-relative path
    location: str                     # constant name / JSON path / attribute
    raw: str                          # original text as found
    size: int | None = None           # bytes, for exact code values
    size_text: tuple[int, int] | None = None   # (binary, decimal) for text values
    types: frozenset[str] = field(default_factory=frozenset)
    seconds: int | None = None        # durations
    context: frozenset[str] = field(default_factory=frozenset)   # what a duration is about
    named: bool = False               # context comes from a constant/key name (precise) rather than free text


# ------------------------------------------------------------------------- extraction


def _walk(node, path: str = "$"):
    if isinstance(node, dict):
        yield path, node
        for k, v in node.items():
            yield from _walk(v, f"{path}.{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _walk(v, f"{path}[{i}]")


def _path_words(path: str) -> str:
    """The last few segments of a JSON path, as words (``$.paths./refills.post.description`` -> refills post)."""
    return " ".join(path.replace("$", "").replace("/", ".").split(".")[-3:])


def _structured_durations(rel: str, path: str, node: dict) -> list[Constraint]:
    out = []
    for key, value in node.items():
        if not isinstance(key, str):
            continue
        where = f"{path}.{key}"
        if isinstance(value, (int, str)) and not isinstance(value, bool):
            sec = duration_from_constant(key, str(value))
            if sec:
                out.append(Constraint(DURATION, rel, where, f"{key}: {value}", seconds=sec,
                                      context=context_tokens(key), named=True))
                continue
        if isinstance(value, str) and key in ("description", "summary", "title"):
            for d in parse_duration_text(value):
                if not d.business:
                    out.append(Constraint(DURATION, rel, where, value, seconds=d.seconds,
                                          context=context_tokens(_path_words(path), value)))
    return out


def _structured_constraints(rel: str, text: str) -> list[Constraint]:
    try:
        doc = json.loads(text) if rel.endswith(".json") else yaml.safe_load(text)
    except (ValueError, yaml.YAMLError):
        return []
    out: list[Constraint] = []
    for path, node in _walk(doc):
        out += _structured_durations(rel, path, node)
        is_file_field = node.get("format") == "binary" or "x-max-size" in node
        if is_file_field:
            for key in ("x-max-size", "maxLength"):
                if isinstance(node.get(key), int):
                    out.append(Constraint(SIZE, rel, f"{path}.{key}", f"{key}: {node[key]}", size=node[key]))
            if isinstance(node.get("description"), str):
                for sv in parse_size_text(node["description"]):
                    out.append(Constraint(SIZE, rel, f"{path}.description", node["description"],
                                          size_text=(sv.binary, sv.decimal)))
        ct = node.get("contentType")
        if isinstance(ct, str) and ".encoding." in f"{path}.":
            types = types_in_text(ct)
            if types:
                out.append(Constraint(TYPES, rel, f"{path}.contentType", f"contentType: {ct}", types=types))
    return out


def extract_constraints(repo: Path | None, scan: RepoScan) -> list[Constraint]:
    out: list[Constraint] = []
    for code in scan.code:
        for name, value in code.constants.items():
            if SIZE_NAME.search(name):
                n = eval_size_expr(value)
                if n is not None:
                    out.append(Constraint(SIZE, code.path, name, f"{name} = {value}", size=n))
            elif TYPE_NAME.search(name):
                types = types_in_text(value)
                if types:
                    out.append(Constraint(TYPES, code.path, name, f"{name} = {value}", types=types))
            sec = duration_from_constant(name, value)
            if sec:
                out.append(Constraint(DURATION, code.path, name, f"{name} = {value}", seconds=sec,
                                      context=context_tokens(name), named=True))
        if repo is None:
            continue
        ext = Path(code.path).suffix.lower()
        path = repo / code.path
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if ext in STRUCTURED_EXT:
            out += _structured_constraints(code.path, text)
        if ext in MARKUP_EXT:
            for mt in ACCEPT_ATTR.finditer(text):
                types = types_in_text(mt.group(1))
                if types:
                    out.append(Constraint(TYPES, code.path, "accept attribute", mt.group(0), types=types))
    return out


def requirement_constraints(rv: RequirementVersion) -> list[Constraint]:
    where = f"{rv.id} v{rv.version}"
    out = [Constraint(SIZE, where, "statement", sv.raw, size_text=(sv.binary, sv.decimal))
           for sv in parse_size_text(rv.statement)]
    types = types_in_text(rv.statement)
    if types:
        out.append(Constraint(TYPES, where, "statement", rv.statement, types=types))
    ctx = context_tokens(rv.statement)
    out += [Constraint(DURATION, where, "statement", d.raw, seconds=d.seconds, context=ctx)
            for d in parse_duration_text(rv.statement) if not d.business]
    return out


def _duration_findings(req_cons: dict, constraints: list[Constraint]) -> list[Finding]:
    """A duration in code or a contract is compared with the ONE requirement it is about: the requirement
    whose statement shares the most context words with it (at least 1 for a named constant or key, 2 for
    free text). Ties are skipped rather than guessed. Equal under any of that requirement's durations = fine."""
    reqs = {rid: (rv, [c for c in cons if c.kind == DURATION]) for rid, (rv, cons) in req_cons.items()}
    reqs = {rid: v for rid, v in reqs.items() if v[1]}
    findings: dict[str, Finding] = {}
    for art in (c for c in constraints if c.kind == DURATION):
        scored = sorted(((len(art.context & cons[0].context), rid) for rid, (_, cons) in reqs.items()), reverse=True)
        if not scored or scored[0][0] < (1 if art.named else 2):
            continue
        if len(scored) > 1 and scored[1][0] == scored[0][0]:
            continue                                     # about two requirements equally: do not guess
        rid = scored[0][1]
        rv, cons = reqs[rid]
        if art.seconds in {c.seconds for c in cons}:
            continue
        stated = ", ".join(dict.fromkeys(c.raw for c in cons))
        fid = finding_id("CONFLICT", "contradiction", rid, rv.version, art.artifact, DURATION)
        if fid in findings:
            findings[fid].evidence = f"{findings[fid].evidence} || {_loc(art.location)}: {art.raw}"
            continue
        shared = ", ".join(sorted(art.context & cons[0].context))
        findings[fid] = Finding(
            finding_id=fid, kind="contradiction", severity=Severity.HIGH, confidence=0.9,
            message=(f"{rid} v{rv.version} states {stated}, but {art.artifact} ({_loc(art.location)}) is "
                     f"{human_duration(art.seconds)}."),
            artifact_ids=[rid, art.artifact],
            evidence=f"requirement: '{stated}' | {art.artifact}: {art.raw} | matched on: {shared}")
    return list(findings.values())


# ------------------------------------------------------------------------- comparison


def _linked_paths(rv: RequirementVersion, links: Iterable[TraceLink]) -> set[str]:
    links = [link for link in links if link.status != LinkStatus.REJECTED]
    tasks = {link.target_id for link in links if link.rel_type == m.ADDRESSED_BY and link.source_id == rv.key}
    steps = {link.target_id for link in links if link.rel_type == m.HAS_PLAN_STEP and link.source_id in tasks}
    files = {link.target_id for link in links
             if (link.rel_type == m.TOUCHES_FILE and link.source_id in tasks)
             or (link.rel_type == m.MODIFIES and link.source_id in steps)}
    return {f.removeprefix("CODE:") for f in files}


def _size_verdict(req: Constraint, art: Constraint) -> str:
    """equal | ambiguous | conflict"""
    req_bin, req_dec = req.size_text  # type: ignore[misc]
    if art.size is not None:
        if art.size == req_bin:
            return "equal"
        return "ambiguous" if art.size == req_dec else "conflict"
    a_bin, a_dec = art.size_text  # type: ignore[misc]
    if a_bin == req_bin:
        return "equal"
    return "ambiguous" if {a_bin, a_dec} & {req_bin, req_dec} else "conflict"


def _loc(location: str) -> str:
    """Readable location: JSON paths are shortened to their last two segments."""
    if location.startswith("$."):
        return ".".join(location.split(".")[-2:])
    return location


def _art_size(art: Constraint) -> str:
    return human_size(art.size) if art.size is not None else art.raw


def check_consistency(requirements: list[RequirementVersion], constraints: list[Constraint],
                      links: Iterable[TraceLink] = ()) -> list[Finding]:
    links = list(links)
    req_cons = {rv.id: (rv, requirement_constraints(rv)) for rv in requirements}
    by_kind: dict[str, list[str]] = {}
    for rid, (_, cons) in req_cons.items():
        for kind in {c.kind for c in cons} - {DURATION}:
            by_kind.setdefault(kind, []).append(rid)

    findings: dict[str, Finding] = {}
    for kind, rids in by_kind.items():
        for rid in rids:
            rv, cons = req_cons[rid]
            scope = None if len(rids) == 1 else _linked_paths(rv, links)
            for rc in (c for c in cons if c.kind == kind):
                for art in constraints:
                    if art.kind != kind or (scope is not None and art.artifact not in scope):
                        continue
                    if kind == SIZE:
                        verdict = _size_verdict(rc, art)
                        if verdict == "equal":
                            continue
                        message = (f"{rid} v{rv.version} states a maximum of {rc.raw}, but {art.artifact} "
                                   f"({_loc(art.location)}) is {_art_size(art)}.")
                        if verdict == "ambiguous":
                            message += (" The values only match if MB means 1,000,000 bytes; the project convention "
                                        "is 1,048,576 bytes.")
                    else:
                        if art.types == rc.types:
                            continue
                        verdict = "conflict"
                        extra, missing = sorted(art.types - rc.types), sorted(rc.types - art.types)
                        parts = []
                        if extra:
                            parts.append(f"also allows {', '.join(t.upper() for t in extra)}")
                        if missing:
                            parts.append(f"does not allow {', '.join(t.upper() for t in missing)}")
                        message = (f"{rid} v{rv.version} allows {', '.join(t.upper() for t in sorted(rc.types))} only, "
                                   f"but {art.artifact} ({_loc(art.location)}) {' and '.join(parts)}.")
                    fkind = "contradiction" if verdict == "conflict" else "unit-ambiguity"
                    key = (fkind, rid, rv.version, art.artifact, kind)
                    fid = finding_id("CONFLICT" if fkind == "contradiction" else "UNIT", *key)
                    evidence = f"requirement: '{rc.raw if kind == SIZE else ', '.join(sorted(rc.types))}' | {art.artifact}: {art.raw}"
                    if fid in findings:                       # same artifact, several locations: merge evidence
                        findings[fid].evidence = f"{findings[fid].evidence} || {_loc(art.location)}: {art.raw}"
                        continue
                    findings[fid] = Finding(
                        finding_id=fid, kind=fkind, message=message,
                        severity=Severity.HIGH if fkind == "contradiction" else Severity.LOW,
                        artifact_ids=[rid, art.artifact], evidence=evidence, confidence=1.0)
    return list(findings.values()) + _duration_findings(req_cons, constraints)
