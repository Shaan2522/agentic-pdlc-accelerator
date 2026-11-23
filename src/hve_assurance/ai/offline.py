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

import math

from hve_assurance.ai.schemas import (
    CandidateCriterion,
    CandidateLink,
    CandidateRequirement,
    ExtractionOutput,
    LinkText,
    QualityReview,
)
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
    r"(or equal|<=|>=|\bwithin\b|\bat most\b|\bat least\b|\bmaximum\b|\bminimum\b|\bup to\b|\blimit\b)",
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


STOPWORDS = frozenset("""
a an and are as at be by can each for from has have in into is it its of on only or so such than that the
their them then there these this to was were when which while will with without within test tests verifies
verify should shall must may using use used per every any all also not no
""".split())
# generic English near-synonyms, mapped onto one canonical token
SYNONYMS = {"oversized": "larger", "exceed": "larger", "exceeds": "larger", "exceeding": "larger",
            "bigger": "larger", "above": "larger", "exact": "equal", "exactly": "equal", "max": "maximum",
            "limit": "maximum", "smaller": "less", "below": "less", "explain": "reason", "explains": "reason",
            "stating": "reason", "states": "reason", "message": "message", "messages": "message"}
LINK_MIN_SCORE = 0.3
LINK_MIN_SHARED = 2
RULE_CONFIDENCE_CAP = 0.9   # lexical overlap is never certain evidence


NON_NORMATIVE = re.compile(
    r"^(purpose|background|introduction|overview|context|executive summary|summary|scope|out of scope|glossary|"
    r"definitions|terms|abbreviations|assumptions|dependencies|references|document (history|control)|"
    r"revision history|change log|approvals?)\b", re.I)


def _non_normative(section: str | None) -> bool:
    """Sections whose prose is context, not obligations (the extraction prompt gives LLMs the same rule)."""
    if not section:
        return False
    title = re.sub(r"^[\d.\s]+", "", section.split(" > ")[-1]).strip()
    return bool(NON_NORMATIVE.match(title))


def tokens(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", text).lower().replace("_", " "))
    out = set()
    for w in words:
        if w in STOPWORDS or (len(w) < 3 and not w.isdigit()):
            continue
        w = SYNONYMS.get(w, w)
        for suffix in ("ing", "ed", "s"):
            if len(w) > 4 + len(suffix) - 1 and w.endswith(suffix):
                w = w[: -len(suffix)]
                break
        out.add(w)
    return out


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


# "accepted or rejected", "success or failure": the criterion covers every outcome, not a failure case
EITHER_OUTCOME = re.compile(r"\b(accept\w*|succe\w*|pass\w*|valid)\s+(or|and)\s+(reject\w*|fail\w*|invalid)\b|"
                            r"\b(reject\w*|fail\w*|invalid)\s+(or|and)\s+(accept\w*|succe\w*|pass\w*|valid)\b", re.I)


def classify_kind(text: str) -> str:
    if NEGATIVE.search(text) and not EITHER_OUTCOME.search(text):
        return "negative"
    if BOUNDARY.search(text):
        return "boundary"
    return "positive"


class OfflineProvider:
    name = "offline"
    link_source = "rule"

    def __init__(self) -> None:
        self.warnings: list[str] = []

    def assess_quality(self, items: list[LinkText]) -> list[QualityReview]:
        """No AI review offline; the deterministic rules in assurance.quality always run."""
        return []

    def explain_impact(self, change: str, items: list[LinkText]) -> dict[str, str]:
        """No AI explanation offline; impact items carry their deterministic evidence."""
        return {}

    # ------------------------------------------------------------------ link recommendation
    def recommend_links(self, sources: list[LinkText], targets: list[LinkText], purpose: str) -> list[CandidateLink]:
        """IDF-weighted token overlap; best target per source above a threshold."""
        if not sources or not targets:
            return []
        target_tokens = {t.id: tokens(t.text) for t in targets}
        n = len(targets)
        df: dict[str, int] = {}
        for toks in target_tokens.values():
            for tok in toks:
                df[tok] = df.get(tok, 0) + 1
        idf = {tok: math.log((n + 1) / (c + 1)) + 1.0 for tok, c in df.items()}

        out: list[CandidateLink] = []
        for src in sources:
            st = tokens(src.text)
            best: tuple[float, str, list[str]] | None = None
            for tgt in targets:
                tt = target_tokens[tgt.id]
                shared = sorted(st & tt)
                if len(shared) < LINK_MIN_SHARED or not tt:
                    continue
                score = sum(idf[t] for t in shared) / sum(idf[t] for t in tt)
                if best is None or score > best[0]:
                    best = (score, tgt.id, shared)
            if best and best[0] >= LINK_MIN_SCORE:
                out.append(CandidateLink(source_id=src.id, target_id=best[1], score=round(RULE_CONFIDENCE_CAP * min(best[0], 1.0), 3),
                                         rationale=f"Shared terms: {', '.join(best[2])}"))
        return out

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
            if _non_normative(block.section):
                continue                       # purpose, background, scope, glossary, assumptions: context only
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
