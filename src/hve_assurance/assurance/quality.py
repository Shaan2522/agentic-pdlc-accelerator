"""Requirement-quality assessment (spec Feature 4). Advisory only: a score never decides whether a
business requirement is valid.

Rule checks always run (deterministic, explainable):
* vague-term          - unmeasurable words ("quickly", "user-friendly", "securely", ...)
* missing-threshold   - a time/performance claim without a number and unit
* multiple-behaviours - several obligations in one statement
* missing-failure-condition - functional/security requirement with no failure case anywhere
* untestable          - no acceptance criteria in the source

When an LLM provider is configured, its review is merged in and labelled ``source: ai``.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from hve_assurance.ai.schemas import LinkText, QualityReview
from hve_assurance.assurance.units import has_threshold, parse_duration_text
from hve_assurance.models import RequirementVersion

VAGUE_TERMS = [
    "as soon as possible", "user-friendly", "user friendly", "high performance", "quickly", "quick", "fast",
    "rapidly", "promptly", "timely", "efficiently", "efficient", "easily", "easy", "simple", "intuitive",
    "seamless", "seamlessly", "robust", "flexible", "adequate", "appropriate", "sufficient", "reasonable",
    "optimal", "minimal", "securely", "modern", "scalable", "etc",
]
VAGUE_RE = re.compile(r"\b(" + "|".join(re.escape(t) for t in VAGUE_TERMS) + r")\b", re.I)
PERFORMANCE_RE = re.compile(r"\b(quick\w*|fast\w*|rapid\w*|prompt\w*|timely|slow\w*|performance|response time|"
                            r"latency|throughput|speed)\b", re.I)
MODAL_RE = re.compile(r"\b(shall|must|should|will)\b", re.I)
FAILURE_RE = re.compile(r"\b(reject\w*|den(y|ied)|fail\w*|error\w*|invalid|never|not|without|unless|otherwise|"
                        r"unauthori[sz]ed|unauthenticated)\b", re.I)
WEIGHT = {"high": 30, "medium": 15, "low": 5}
QUESTION = {
    "vague-term": "What measurable criterion defines '{evidence}'?",
    "missing-threshold": "What is the target value and unit (for example seconds at the 95th percentile)?",
    "multiple-behaviours": "Should these behaviours be split into separate, independently testable requirements?",
    "missing-failure-condition": "What must happen when this cannot be met (rejection, error message, alert)?",
    "untestable": "Which observable outcomes would prove this requirement is met?",
}


@dataclass
class Issue:
    rule: str
    severity: str
    message: str
    evidence: str | None = None
    source: str = "rule"


@dataclass
class QualityResult:
    requirement_id: str
    version: int
    content_hash: str
    statement: str
    score: int
    issues: list[Issue] = field(default_factory=list)
    questions: list[str] = field(default_factory=list)
    suggested_rewrite: str | None = None
    sources: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return asdict(self)


def rule_issues(rv: RequirementVersion) -> list[Issue]:
    s = rv.statement
    issues: list[Issue] = []
    vague = sorted({m.group(1).lower() for m in VAGUE_RE.finditer(s)})
    for term in vague:
        issues.append(Issue("vague-term", "medium", f"'{term}' is not measurable.", term))
    perf = PERFORMANCE_RE.search(s)
    measurable = has_threshold(s) or bool(parse_duration_text(s))
    if perf and not measurable:
        issues.append(Issue("missing-threshold", "high",
                            "Performance or timing claim without a numeric threshold and unit.", perf.group(0)))
    elif vague and not measurable:
        issues.append(Issue("missing-threshold", "high",
                            "Vague claim without any measurable threshold or target.", vague[0]))
    modals = MODAL_RE.findall(s)
    if len(modals) >= 2 or re.search(r"\band then\b|;\s*\w+", s, re.I):
        clause = re.search(r"\band then\b[^.]*", s, re.I)
        issues.append(Issue("multiple-behaviours", "medium", "More than one behaviour in a single requirement.",
                            clause.group(0) if clause else None))
    source_acs = [a for a in rv.acceptance_criteria if a.origin == "source"]
    if not source_acs:
        issues.append(Issue("untestable", "medium", "No acceptance criteria in the source document; "
                            "generated criteria are proposals that need review."))
    if rv.req_type in ("functional", "security") and not FAILURE_RE.search(s) and \
            not any(a.kind == "negative" for a in rv.acceptance_criteria):
        issues.append(Issue("missing-failure-condition", "low", "No failure or rejection behaviour is specified."))
    return issues


def _score(issues: list[Issue]) -> int:
    return max(0, 100 - sum(WEIGHT.get(i.severity, 10) for i in issues))


def assess(requirements: list[RequirementVersion], provider=None) -> list[QualityResult]:
    ai: dict[str, QualityReview] = {}
    if provider is not None and getattr(provider, "name", "offline") != "offline":
        known = {rv.id for rv in requirements}
        for review in provider.assess_quality([LinkText(id=rv.id, text=rv.statement) for rv in requirements]):
            if review.requirement_id in known:          # ignore reviews for IDs the model made up
                ai[review.requirement_id] = review

    results = []
    for rv in requirements:
        issues = rule_issues(rv)
        sources = ["rules"]
        questions = [QUESTION[i.rule].format(evidence=i.evidence or "") for i in issues if i.rule in QUESTION]
        rewrite = None
        review = ai.get(rv.id)
        if review is not None:
            sources.append(getattr(provider, "name", "ai"))
            have = {(i.rule, (i.evidence or "").lower()) for i in issues}
            for ai_issue in review.issues:
                if (ai_issue.rule, (ai_issue.evidence or "").lower()) not in have:
                    issues.append(Issue(ai_issue.rule, ai_issue.severity, ai_issue.message, ai_issue.evidence, "ai"))
            questions += review.clarifying_questions
            rewrite = review.suggested_rewrite
        results.append(QualityResult(
            requirement_id=rv.id, version=rv.version, content_hash=rv.content_hash or "", statement=rv.statement,
            score=_score(issues), issues=issues, questions=list(dict.fromkeys(q for q in questions if q))[:5],
            suggested_rewrite=rewrite, sources=sources))
    return results
