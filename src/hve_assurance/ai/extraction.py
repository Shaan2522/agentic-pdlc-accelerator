"""Source-backed requirement and acceptance-criterion extraction (spec Features 2 and 3).

Takes untrusted provider candidates and turns them into canonical ``RequirementVersion`` objects:

* Every source quote is validated against the document (normalized match). A match yields the
  original line span as the provenance pointer. No match -> warning + relabel ``ai-proposed``.
* An explicit ID is kept only if it literally appears in the source next to the matched passage;
  otherwise a deterministic pointer-derived ID is used (never extraction order).
* Requirements without source criteria get *generated* criteria, labelled ``ai-proposed``.
* Everything starts as ``proposed-for-review``. Nothing is ever auto-approved.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from hve_assurance.ai.llm import LLMProvider
from hve_assurance.ai.schemas import CandidateCriterion, CandidateRequirement
from hve_assurance.hashing import hash_requirement_version
from hve_assurance.ids import (
    EXPLICIT_AC_ID,
    EXPLICIT_REQ_ID,
    ai_proposed_requirement_id,
    derived_requirement_id,
    finding_id,
    generated_ac_id,
)
from hve_assurance.ingest.brd_parser import BRDDocument
from hve_assurance.models import (
    AcceptanceCriterion,
    Classification,
    Finding,
    RequirementVersion,
    ReviewStatus,
    Severity,
    SourcePointer,
)
from hve_assurance.textnorm import find_quote, normalize


@dataclass
class ExtractionResult:
    requirements: list[RequirementVersion] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)

    def by_id(self) -> dict[str, RequirementVersion]:
        return {r.id: r for r in self.requirements}


def _id_near(lines: list[str], ident: str, line_start: int, line_end: int, before: int = 2) -> bool:
    lo = max(0, line_start - 1 - before)
    return any(ident in lines[k] for k in range(lo, min(line_end, len(lines))))


LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
HEADING = re.compile(r"^\s{0,3}#{1,6}\s")


def _in_criteria_block(lines: list[str], rv, span: tuple[int, int]) -> bool:
    """A source criterion without an explicit ID must be a list item AFTER its requirement's statement and
    before the next heading (the requirement's own criteria list), never the statement or another passage."""
    ptr = rv.source_pointer
    if not ptr or not ptr.line_end:
        return False
    start, end = span
    if start <= ptr.line_end:
        return False
    if any(HEADING.match(lines[k]) for k in range(ptr.line_end, min(start - 1, len(lines)))):
        return False
    return bool(LIST_ITEM.match(lines[start - 1])) if 0 < start <= len(lines) else False


def _warn(kind: str, artifact: str, message: str, severity: Severity = Severity.MEDIUM,
          evidence: str | None = None) -> Finding:
    return Finding(finding_id=finding_id("WARN", kind, artifact, message), kind=kind, message=message,
                   severity=severity, artifact_ids=[artifact], evidence=evidence)


class _Builder:
    def __init__(self, doc: BRDDocument, project_id: str):
        self.doc = doc
        self.lines = doc.text.splitlines()
        self.project_id = project_id
        self.findings: list[Finding] = []

    # -------------------------------------------------------------- requirement
    def requirement(self, cand: CandidateRequirement) -> RequirementVersion:
        doc = self.doc
        wants_source = cand.classification != "ai-proposed"
        span = find_quote(doc.text, cand.source_quote) if (wants_source and cand.source_quote) else None
        warnings: list[str] = []

        if span:
            section = doc.section_at(span[0])
            section_title = section.title if section else cand.source_section
            classification = Classification(cand.classification)
            pointer = SourcePointer(document=doc.path, section=section_title, line_start=span[0],
                                    line_end=span[1], quote=cand.source_quote)
        else:
            section_title = cand.source_section
            classification = Classification.AI_PROPOSED
            pointer = SourcePointer(document=doc.path, section=section_title, quote=cand.source_quote)
            if wants_source:
                warnings.append("Source quote not found in document; relabelled ai-proposed.")

        rid: str | None = None
        if cand.requirement_id:
            if EXPLICIT_REQ_ID.fullmatch(cand.requirement_id) and span and _id_near(self.lines, cand.requirement_id, *span):
                rid = cand.requirement_id
            else:
                warnings.append(f"ID {cand.requirement_id!r} not found next to the source passage; derived ID used.")
        if rid is None:
            rid = (derived_requirement_id(doc.path, section_title, *span) if span
                   else ai_proposed_requirement_id(doc.path, section_title, cand.statement))

        rv = RequirementVersion(
            id=rid, project_id=self.project_id, title=cand.statement[:80], source=doc.path,
            source_pointer=pointer, statement=cand.statement.strip(), req_type=cand.req_type,
            classification=classification, confidence=cand.confidence,
            review_status=ReviewStatus.PROPOSED, warnings=warnings)
        for w in warnings:
            self.findings.append(_warn("missing-source-evidence" if "quote" in w else "id-not-in-source",
                                       rid, w, evidence=cand.source_quote))
        return rv

    # -------------------------------------------------------------- criteria
    def criterion(self, rv: RequirementVersion, cand: CandidateCriterion) -> AcceptanceCriterion:
        span = None
        warnings: list[str] = []
        if cand.origin == "source":
            span = find_quote(self.doc.text, cand.source_quote or cand.text)
            explicit = bool(span and cand.criterion_id and EXPLICIT_AC_ID.fullmatch(cand.criterion_id)
                            and _id_near(self.lines, cand.criterion_id, *span, before=0))
            if span and not explicit and not _in_criteria_block(self.lines, rv, span):
                # The text exists in the document, but not as a criterion of this requirement (e.g. the
                # statement itself or a sentence elsewhere): it is not a source criterion.
                warnings.append(f"Quoted text at lines {span[0]}-{span[1]} is not a criterion of {rv.id} in the "
                                "source; relabelled generated / ai-proposed.")
                span = None
        if span:
            cid = None
            if cand.criterion_id:
                if EXPLICIT_AC_ID.fullmatch(cand.criterion_id) and _id_near(self.lines, cand.criterion_id, *span, before=0):
                    cid = cand.criterion_id
                else:
                    warnings.append(f"Criterion ID {cand.criterion_id!r} not found on the source line; generated ID used.")
            ac = AcceptanceCriterion(
                id=cid or generated_ac_id(rv.id, normalize(cand.text)), project_id=self.project_id,
                requirement_id=rv.id, version=rv.version, text=cand.text.strip(), origin="source",
                kind=cand.kind, classification=Classification.EXPLICIT, review_status=ReviewStatus.PROPOSED,
                source=self.doc.path,
                source_pointer=SourcePointer(document=self.doc.path, section=rv.source_pointer.section if rv.source_pointer else None,
                                             line_start=span[0], line_end=span[1], quote=cand.source_quote or cand.text),
                warnings=warnings)
        else:
            if cand.origin == "source" and not warnings:
                warnings.append("Criterion text not found in source; relabelled generated / ai-proposed.")
            ac = AcceptanceCriterion(
                id=generated_ac_id(rv.id, normalize(cand.text)), project_id=self.project_id,
                requirement_id=rv.id, version=rv.version, text=cand.text.strip(), origin="generated",
                kind=cand.kind, classification=Classification.AI_PROPOSED, review_status=ReviewStatus.PROPOSED,
                warnings=warnings)
        for w in warnings:
            self.findings.append(_warn("criterion-provenance", ac.id, w, Severity.LOW))
        return ac


def extract_requirements(document: BRDDocument, provider: LLMProvider, project_id: str = "default",
                         generate_missing_criteria: bool = True) -> ExtractionResult:
    builder = _Builder(document, project_id)
    output = provider.extract_requirements(document)
    result: dict[str, RequirementVersion] = {}

    for cand in output.requirements:
        rv = builder.requirement(cand)
        if rv.id in result:
            builder.findings.append(_warn("duplicate-requirement", rv.id,
                                          f"Duplicate extraction of {rv.id} ignored.", Severity.LOW))
            continue
        seen: set[str] = set()
        for c in cand.acceptance_criteria:
            ac = builder.criterion(rv, c)
            if ac.id not in seen:
                seen.add(ac.id)
                rv.acceptance_criteria.append(ac)
        if generate_missing_criteria and not any(ac.origin == "source" for ac in rv.acceptance_criteria):
            for c in provider.generate_criteria(rv.statement, rv.req_type):
                ac = builder.criterion(rv, c.model_copy(update={"origin": "generated", "source_quote": None}))
                if ac.id not in seen:
                    seen.add(ac.id)
                    rv.acceptance_criteria.append(ac)
            builder.findings.append(_warn("no-source-criteria", rv.id,
                                          f"{rv.id} has no acceptance criteria in the source; "
                                          f"{len(rv.acceptance_criteria)} generated criteria proposed for review.",
                                          Severity.LOW))
        rv.content_hash = hash_requirement_version(rv)
        result[rv.id] = rv

    builder.findings += _missed_explicit_ids(document, set(result))
    return ExtractionResult(list(result.values()), builder.findings)


def _missed_explicit_ids(document: BRDDocument, extracted: set[str]) -> list[Finding]:
    """Deterministic completeness check: a source paragraph that starts with an explicit requirement ID the
    provider did not return is reported (never silently added - a human decides)."""
    out = []
    for block in document.blocks:
        if block.kind != "paragraph":
            continue
        head = block.text.replace("*", "").lstrip()[:40]
        m = EXPLICIT_REQ_ID.match(head)
        if m and m.group(0) not in extracted:
            rid = m.group(0)
            out.append(_warn("possible-missed-requirement", rid,
                             f"{rid} appears in {document.path} (lines {block.line_start}-{block.line_end}) but was "
                             f"not extracted. Review the source passage or re-run extraction.",
                             Severity.MEDIUM, evidence=block.text[:300]))
    return out
