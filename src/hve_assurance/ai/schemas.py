"""Structured outputs exchanged with LLM providers.

These are the *candidate* shapes an AI provider returns. They are never trusted directly:
``ai.extraction`` validates quotes against the source, assigns deterministic IDs, and forces every
item into ``proposed-for-review`` before it becomes a canonical ``RequirementVersion``.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

CriterionKind = Literal["positive", "negative", "boundary", "other"]


class CandidateCriterion(BaseModel):
    criterion_id: str | None = Field(None, description="ID exactly as written in the source, else null")
    text: str = Field(description="Observable, testable condition")
    kind: CriterionKind = "other"
    origin: Literal["source", "generated"] = Field(
        "source", description="'source' if the criterion is written in the document, 'generated' if proposed"
    )
    source_quote: str | None = Field(None, description="Verbatim passage supporting a source criterion")


class CandidateRequirement(BaseModel):
    requirement_id: str | None = Field(None, description="ID exactly as written in the source, else null")
    statement: str
    req_type: Literal["functional", "non-functional", "security", "compliance", "other"] = "functional"
    source_section: str | None = None
    source_quote: str | None = Field(None, description="Verbatim supporting passage from the source")
    classification: Literal["explicit", "derived", "ai-proposed"] = "explicit"
    confidence: float = Field(0.8, ge=0.0, le=1.0)
    acceptance_criteria: list[CandidateCriterion] = Field(default_factory=list)


class ExtractionOutput(BaseModel):
    requirements: list[CandidateRequirement] = Field(default_factory=list)


class CriteriaOutput(BaseModel):
    criteria: list[CandidateCriterion] = Field(default_factory=list)


class LinkText(BaseModel):
    """An artifact offered for link recommendation: an ID plus the text describing it."""

    id: str
    text: str


class CandidateLink(BaseModel):
    source_id: str
    target_id: str
    score: float = Field(ge=0.0, le=1.0)
    rationale: str


class LinkOutput(BaseModel):
    links: list[CandidateLink] = Field(default_factory=list)


QualityRule = Literal["vague-term", "missing-threshold", "multiple-behaviours", "missing-observable-response",
                      "missing-failure-condition", "untestable", "ambiguous-scope", "security-privacy-gap", "other"]


class QualityIssue(BaseModel):
    rule: QualityRule
    severity: Literal["low", "medium", "high"] = "medium"
    evidence: str | None = Field(None, description="Exact words from the statement that trigger the issue")
    message: str


class QualityReview(BaseModel):
    requirement_id: str
    issues: list[QualityIssue] = Field(default_factory=list)
    clarifying_questions: list[str] = Field(default_factory=list)
    suggested_rewrite: str | None = Field(None, description="Measurable, testable rewrite; null if fine")


class QualityOutput(BaseModel):
    reviews: list[QualityReview] = Field(default_factory=list)


class ImpactExplanation(BaseModel):
    key: str = Field(description="Exactly one of the given item keys")
    explanation: str = Field(description="One or two sentences: why this artifact may need to change")


class ImpactExplanationOutput(BaseModel):
    explanations: list[ImpactExplanation] = Field(default_factory=list)
