"""Requirements analyst agent: makes requirement extraction complete.

After the first extraction pass it inspects the document with tools - section list, section text,
completeness check, quote verifier - and submits any requirements that were missed. Its submissions
are materialised by ``ai.extraction`` exactly like first-pass output: quotes verified against the
source, explicit IDs checked, everything ``proposed-for-review``. It never edits or deletes existing
requirements.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, Field

from hve_assurance.agents.runtime import Agent, NoArgs, Policy, Tool
from hve_assurance.ai.extraction import ExtractionResult, extract_requirements
from hve_assurance.ai.offline import STRONG_MODAL, _non_normative
from hve_assurance.ai.schemas import CandidateCriterion, CandidateRequirement, ExtractionOutput
from hve_assurance.ids import EXPLICIT_AC_ID, EXPLICIT_REQ_ID
from hve_assurance.ai.offline import OfflineProvider
from hve_assurance.ingest.brd_parser import BRDDocument, parse_markdown
from hve_assurance.textnorm import find_quote

SYSTEM = """You are the Requirements Analyst agent in an assurance tool. A first extraction pass has already run.
Your job: make the requirement list COMPLETE, without inventing anything.

Procedure:
1. Call completeness_check to see explicit requirement IDs and obligation sentences that are not yet extracted.
2. For each gap, call read_section to read the exact text, including any acceptance criteria listed under it
   (include them in acceptance_criteria with their IDs exactly as written, origin "source").
3. For every requirement you will add, call verify_quote with the verbatim passage (without the ID prefix).
   Only submit passages that verify.
4. Call submit once with the missing requirements (an empty list if nothing is missing). For each one give the
   requirement ID if the document writes one, the verified passage, and its written acceptance criteria as
   {criterion_id, quote} pairs.

Rules: copy requirement IDs and quotes exactly as written. Background, scope, glossary and assumption text is not a
requirement. Never re-submit requirements that are already extracted. Your submission is a proposal: deterministic
checks and a human review follow."""


class SectionArgs(BaseModel):
    section: str = Field(description="Section heading exactly as listed by list_sections")


class QuoteArgs(BaseModel):
    quote: str = Field(description="Verbatim passage from the document")


class MissingCriterion(BaseModel):
    criterion_id: str | None = Field(None, description="Criterion ID exactly as written, e.g. AC-018-01, else null")
    quote: str = Field(description="Verbatim criterion text from the document")


class MissingRequirement(BaseModel):
    requirement_id: str | None = Field(None, description="Requirement ID exactly as written in the document, else null")
    quote: str = Field(description="Verbatim requirement passage, verified with verify_quote")
    section: str | None = Field(None, description="Section heading")
    criteria: list[MissingCriterion] = Field(default_factory=list, description="Acceptance criteria written for it")


class AnalystOutput(BaseModel):
    requirements: list[MissingRequirement] = Field(default_factory=list,
                                                   description="Only requirements that are missing from the extraction")
    notes: str = Field("", description="Short summary of what was checked and found")


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("**", "")).strip()


class RequirementsAnalyst(Agent):
    name = "requirements-analyst"
    system_prompt = SYSTEM
    output_model = AnalystOutput

    def __init__(self, document: BRDDocument, extraction: ExtractionResult):
        self.doc = document
        self.extraction = extraction
        self.lines = document.text.splitlines()

    # ------------------------------------------------------------------ tool implementations
    def _extracted_spans(self) -> list[tuple[int, int]]:
        return [(r.source_pointer.line_start, r.source_pointer.line_end) for r in self.extraction.requirements
                if r.source_pointer and r.source_pointer.line_start]

    def list_sections(self, _: NoArgs) -> list[dict]:
        extracted = {r.id for r in self.extraction.requirements}
        out = []
        for s in self.doc.sections:
            text = "\n".join(self.lines[s.line_start - 1:s.line_end])
            ids = sorted(set(EXPLICIT_REQ_ID.findall(text)))
            out.append({"section": s.title, "lines": f"{s.line_start}-{s.line_end}", "explicit_ids": ids,
                        "already_extracted": [i for i in ids if i in extracted]})
        return out

    def read_section(self, a: SectionArgs) -> dict:
        sec = next((s for s in self.doc.sections if s.title.strip().lower() == a.section.strip().lower()), None)
        if sec is None:
            return {"error": f"no section {a.section!r}; call list_sections"}
        end = min(sec.line_end, sec.line_start + 60)
        return {"section": sec.title, "text": "\n".join(f"{i:>4}| {self.lines[i - 1]}" for i in range(sec.line_start, end + 1))}

    def completeness_check(self, _: NoArgs) -> dict:
        extracted = {r.id for r in self.extraction.requirements}
        spans = self._extracted_spans()
        missing, uncovered = [], []
        for b in self.doc.blocks:
            if b.kind != "paragraph":
                continue
            head = b.text.replace("*", "").lstrip()
            m = EXPLICIT_REQ_ID.match(head)
            covered = any(a <= b.line_end and e >= b.line_start for a, e in spans)
            if m and m.group(0) not in extracted:
                missing.append({"id": m.group(0), "section": b.section, "lines": f"{b.line_start}-{b.line_end}"})
            elif not m and not covered and STRONG_MODAL.search(b.text) and not _non_normative(b.section):
                uncovered.append({"section": b.section, "lines": f"{b.line_start}-{b.line_end}", "text": _clean(b.text)[:300]})
        return {"extracted_count": len(extracted), "missing_explicit_ids": missing, "uncovered_obligations": uncovered}

    def verify_quote(self, a: QuoteArgs) -> dict:
        span = find_quote(self.doc.text, a.quote)
        if not span:
            return {"found": False}
        sec = self.doc.section_at(span[0])
        return {"found": True, "line_start": span[0], "line_end": span[1], "section": sec.title if sec else None}

    def tools(self) -> list[Tool]:
        return [
            Tool("list_sections", "List document sections with the explicit requirement IDs each contains.", NoArgs,
                 self.list_sections),
            Tool("read_section", "Read a section's text with line numbers.", SectionArgs, self.read_section),
            Tool("completeness_check", "Deterministic check: explicit IDs and obligation sentences not yet extracted.",
                 NoArgs, self.completeness_check),
            Tool("verify_quote", "Check that a passage appears verbatim in the document (normalised).", QuoteArgs,
                 self.verify_quote),
        ]

    # ------------------------------------------------------------------ deterministic procedure (offline)
    def policy(self) -> Policy:
        check = (yield "Check which requirements the first pass missed.", [("completeness_check", {})])[0]
        gaps = check["missing_explicit_ids"] + check["uncovered_obligations"]
        found: list[dict] = []
        for gap in gaps:
            lo, hi = (int(x) for x in gap["lines"].split("-"))
            text = _clean(" ".join(self.lines[lo - 1:hi]))
            rid = gap.get("id")
            statement = re.sub(rf"^\W*{re.escape(rid)}\W*[:\-]\s*", "", text) if rid else text
            yield f"Read section {gap['section']} for the full text and criteria.", [
                ("read_section", {"section": gap["section"]})]
            ok = (yield f"Verify the passage for {rid or gap['section']}.", [("verify_quote", {"quote": statement})])[0]
            if ok.get("found"):
                found.append(MissingRequirement(
                    requirement_id=rid, quote=statement, section=gap["section"],
                    criteria=written_criteria(self.doc, statement)).model_dump())
        yield (f"{len(found)} missing requirement(s) verified." if found else "Nothing is missing."), [
            ("submit", {"requirements": found, "notes": f"checked {len(gaps)} gap(s)"})]


class _Fixed:
    """Feeds agent candidates through the normal extraction materialiser."""

    def __init__(self, candidates: list[CandidateRequirement], provider):
        self.candidates, self.provider, self.name = candidates, provider, "requirements-analyst"

    def extract_requirements(self, document):
        return ExtractionOutput(requirements=self.candidates)

    def generate_criteria(self, statement, req_type):
        return self.provider.generate_criteria(statement, req_type)


def written_criteria(document: BRDDocument, quote: str) -> list[MissingCriterion]:
    """Acceptance criteria written under a verified passage in its own section (generic parsing rules)."""
    span = find_quote(document.text, quote)
    sec = document.section_at(span[0]) if span else None
    if sec is None:
        return []
    raw = "\n".join(document.text.splitlines()[sec.line_start - 1:sec.line_end])
    for cand in OfflineProvider().extract_requirements(parse_markdown(raw, "section")).requirements:
        if _clean(cand.statement) == _clean(quote) or _clean(quote) in _clean(cand.statement):
            return [MissingCriterion(criterion_id=c.criterion_id, quote=c.source_quote or c.text)
                    for c in cand.acceptance_criteria if c.origin == "source"]
    return []


def _id_written_at(document: BRDDocument, quote: str, pattern: re.Pattern) -> str | None:
    """The explicit ID written immediately before a verified passage on its first line, if any (read, never guessed)."""
    span = find_quote(document.text, quote)
    if not span:
        return None
    line = document.text.splitlines()[span[0] - 1].replace("*", "")
    head = line.split(quote.split()[0], 1)[0] if quote.split() else line
    m = pattern.search(head)
    return m.group(0) if m else None


def _candidate(document: BRDDocument, item: MissingRequirement) -> CandidateRequirement:
    quote = _clean(item.quote)
    # The agent may leave out the written criteria; they are read from the source, never generated, if present.
    written = item.criteria or written_criteria(document, quote)
    criteria = [CandidateCriterion(criterion_id=c.criterion_id or _id_written_at(document, _clean(c.quote), EXPLICIT_AC_ID),
                                   text=_clean(c.quote), source_quote=_clean(c.quote), origin="source")
                for c in written]
    return CandidateRequirement(
        requirement_id=item.requirement_id or _id_written_at(document, quote, EXPLICIT_REQ_ID), statement=quote,
        source_section=item.section, source_quote=quote, classification="explicit", confidence=0.85,
        acceptance_criteria=criteria)


def integrate(document: BRDDocument, extraction: ExtractionResult, output: dict | None, provider, run_id: str,
              project_id: str) -> list[str]:
    """Verify and add the agent's submissions. Returns the IDs that were added."""
    if not output or not output.get("requirements"):
        return []
    items = [MissingRequirement.model_validate(c) for c in output["requirements"]]
    candidates = [_candidate(document, i) for i in items]
    result = extract_requirements(document, _Fixed(candidates, provider), project_id=project_id)
    existing = {r.id for r in extraction.requirements}
    added = []
    for rv in result.requirements:
        if rv.id in existing:
            continue
        verified = rv.classification.value != "ai-proposed"
        rv.warnings.append(f"Added by the requirements-analyst agent (run {run_id}); "
                           + ("source passage verified." if verified else "its passage could not be verified in the source."))
        extraction.requirements.append(rv)
        added.append(rv.id)
    extraction.findings += [f for f in result.findings if f.kind != "possible-missed-requirement"]
    return added
