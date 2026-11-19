"""Deterministic, network-free provider.

Generic rules only - no dataset-specific identifiers, filenames or phrases (a test enforces this).
It exists so the full pipeline, tests and demo run without credentials, and as a baseline that the
Azure provider is evaluated against.

Rules:
* A paragraph is a requirement if it starts with an ``<PREFIX>-<number>`` style ID, or a sentence in
  it uses a strong modal verb (shall / must / should / is required to). Weak modals (may, will,
  can) alone do not make a requirement.
* List items after an "Acceptance criteria" lead-in, or starting with a criterion-style ID, are
  acceptance criteria of the nearest preceding requirement in the same section.
* Criterion kind: negative (reject/deny/invalid/never/without/4xx), else boundary (limits,
  "or equal", "within", "at most"), else positive.
"""

from __future__ import annotations

import re

from hve_assurance.ai.schemas import CandidateCriterion, CandidateRequirement, ExtractionOutput
from hve_assurance.ids import EXPLICIT_AC_ID, EXPLICIT_REQ_ID
from hve_assurance.ingest.brd_parser import Block, BRDDocument

STRONG_MODAL = re.compile(r"\b(shall|must|should|is required to|are required to)\b", re.I)
CRITERIA_LEADIN = re.compile(r"^\W*acceptance criteria\W*$", re.I)
LEADING_ID = re.compile(r"^\W*([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*-\d+)\W*[:\-–—]\s*")
SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")

NEGATIVE = re.compile(
    r"\b(reject\w*|den(y|ied)|invalid|never|without|unauthori[sz]ed|unauthenticated|infected|"
    r"fail\w*|error|blocked|4\d\d)\b", re.I)
BOUNDARY = re.compile(
    r"(or equal|<=|>=|\bwithin\b|\bat most\b|\bat least\b|\bmaximum\b|\bminimum\b|\bup to\b|\bexactly\b|\blimit\b)",
    re.I)
THRESHOLD = re.compile(
    r"\b(\d+(?:\.\d+)?)\s*(kb|mb|gb|ms|milliseconds?|seconds?|minutes?|hours?|days?|years?|%)", re.I)

TYPE_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("security", re.compile(r"\b(authenticat\w*|authori[sz]\w*|encrypt\w*|malware|virus|password|"
                            r"aes-?\d+|tls|access control|permission\w*)\b", re.I)),
    ("compliance", re.compile(r"\b(retain\w*|retention|regulat\w*|gdpr|legal|statutory)\b", re.I)),
    ("non-functional", re.compile(r"\b(quick\w*|fast\w*|performance|latency|keyboard|accessib\w*|"
                                  r"usab\w*|availability|scalab\w*|responsive\w*)\b", re.I)),
]


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("**", "").replace("`", "")).strip()


def _strip_leading_id(text: str) -> tuple[str | None, str]:
    cleaned = _clean(text)
    m = LEADING_ID.match(cleaned)
    if m:
        return m.group(1), cleaned[m.end():].strip()
    return None, cleaned


def classify_type(text: str) -> str:
    for name, pattern in TYPE_RULES:
        if pattern.search(text):
            return name
    return "functional"


def classify_kind(text: str) -> str:
    if NEGATIVE.search(text):
        return "negative"
    if BOUNDARY.search(text):
        return "boundary"
    return "positive"


class OfflineProvider:
    name = "offline"

    # ------------------------------------------------------------------ extraction
    def extract_requirements(self, document: BRDDocument) -> ExtractionOutput:
        found: list[CandidateRequirement] = []
        current: CandidateRequirement | None = None
        current_section: str | None = None
        in_criteria = False

        for block in document.blocks:
            if block.section != current_section:
                current_section, current, in_criteria = block.section, None, False
            if block.kind in {"table", "quote"}:
                continue

            ident, body = _strip_leading_id(block.text)
            is_ac_id = bool(ident and EXPLICIT_AC_ID.fullmatch(ident))
            is_req_id = bool(ident and EXPLICIT_REQ_ID.fullmatch(ident))

            if block.kind == "paragraph" and CRITERIA_LEADIN.match(_clean(block.text)):
                in_criteria = True
                continue

            if is_ac_id or (in_criteria and block.kind == "list_item"):
                if current is not None:
                    current.acceptance_criteria.append(CandidateCriterion(
                        criterion_id=ident if is_ac_id else None, text=body, kind=classify_kind(body),
                        origin="source", source_quote=body))
                continue

            if block.kind != "paragraph":
                continue
            in_criteria = False

            if is_req_id:
                current = self._requirement(ident, body, block, confidence=0.95)
                found.append(current)
                continue
            for sentence in SENTENCE_SPLIT.split(body):
                if STRONG_MODAL.search(sentence):
                    current = self._requirement(None, sentence.strip(), block, confidence=0.8)
                    found.append(current)
        return ExtractionOutput(requirements=found)

    @staticmethod
    def _requirement(ident: str | None, statement: str, block: Block, confidence: float) -> CandidateRequirement:
        return CandidateRequirement(
            requirement_id=ident, statement=statement, req_type=classify_type(statement),
            source_section=block.section, source_quote=statement, classification="explicit",
            confidence=confidence)

    # ------------------------------------------------------------------ criteria generation
    def generate_criteria(self, statement: str, req_type: str) -> list[CandidateCriterion]:
        m = THRESHOLD.search(statement)
        if m:
            limit = f"{m.group(1)} {m.group(2)}"
            return [
                CandidateCriterion(text=f"Behaviour exactly at the stated limit ({limit}) meets the requirement.",
                                   kind="boundary", origin="generated"),
                CandidateCriterion(text=f"Exceeding the stated limit ({limit}) is detected and reported as a failure.",
                                   kind="negative", origin="generated"),
            ]
        return [CandidateCriterion(
            text=f"An observable test demonstrates that: {statement.rstrip('.')}.",
            kind="positive", origin="generated")]
