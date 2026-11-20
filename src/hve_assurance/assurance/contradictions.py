"""Deterministic cross-artifact consistency checks (spec Feature 11, PoC scope: file size and file type).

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
    eval_size_expr,
    human_size,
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

SIZE, TYPES = "max-size", "file-types"


@dataclass(frozen=True)
class Constraint:
    kind: str                         # max-size | file-types
    artifact: str                     # repo-relative path
    location: str                     # constant name / JSON path / attribute
    raw: str                          # original text as found
    size: int | None = None           # bytes, for exact code values
    size_text: tuple[int, int] | None = None   # (binary, decimal) for text values
    types: frozenset[str] = field(default_factory=frozenset)


# ------------------------------------------------------------------------- extraction


def _walk(node, path: str = "$"):
    if isinstance(node, dict):
        yield path, node
        for k, v in node.items():
            yield from _walk(v, f"{path}.{k}")
    elif isinstance(node, list):
        for i, v in enumerate(node):
            yield from _walk(v, f"{path}[{i}]")


def _structured_constraints(rel: str, text: str) -> list[Constraint]:
    try:
        doc = json.loads(text) if rel.endswith(".json") else yaml.safe_load(text)
    except (ValueError, yaml.YAMLError):
        return []
    out: list[Constraint] = []
    for path, node in _walk(doc):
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
    return out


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
        for kind in {c.kind for c in cons}:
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
    return list(findings.values())
