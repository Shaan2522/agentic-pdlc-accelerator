"""LLM provider protocol and factory.

Providers only *propose*. Everything they return passes through deterministic validation before it
reaches the assurance graph (trust model: AI proposes, deterministic evidence verifies, humans approve).
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from hve_assurance.ai.schemas import CandidateCriterion, CandidateLink, ExtractionOutput, LinkText, QualityReview
from hve_assurance.config import Settings, load_settings
from hve_assurance.ingest.brd_parser import BRDDocument


@runtime_checkable
class LLMProvider(Protocol):
    name: str
    link_source: str          # how its link proposals are labelled: "rule" (offline) or "semantic" (LLM)

    def recommend_links(self, sources: list[LinkText], targets: list[LinkText],
                        purpose: str) -> list[CandidateLink]:
        """Propose at most one target per source. Proposals are never trusted as verified links."""
        ...

    def extract_requirements(self, document: BRDDocument) -> ExtractionOutput:
        """Propose requirements (with source quotes) and their source acceptance criteria."""
        ...

    def generate_criteria(self, statement: str, req_type: str) -> list[CandidateCriterion]:
        """Propose acceptance criteria for a requirement that has none in the source."""
        ...

    def assess_quality(self, items: list[LinkText]) -> list[QualityReview]:
        """Advisory AI quality review (rule-based checks run separately in assurance.quality)."""
        ...

    def explain_impact(self, change: str, items: list[LinkText]) -> dict[str, str]:
        """Explain already-selected impact items (key -> text). Must never add items."""
        ...


def get_provider(name: str | None = None, settings: Settings | None = None) -> LLMProvider:
    settings = settings or load_settings()
    name = (name or settings.llm_provider).lower()
    if name == "offline":
        from hve_assurance.ai.offline import OfflineProvider

        return OfflineProvider()
    if name == "groq":
        if not settings.groq_configured:
            raise ValueError("Groq provider selected but GROQ_API_KEY is not set in .env")
        from hve_assurance.ai.openai_compat import groq_provider

        return groq_provider(settings.groq_api_key, settings.groq_model, settings.groq_base_url, settings.llm_cache_dir)
    if name == "azure":
        if not settings.azure_configured:
            raise ValueError("Azure provider selected but AZURE_OPENAI_ENDPOINT / _API_KEY / _DEPLOYMENT are not set")
        from hve_assurance.ai.openai_compat import azure_provider

        return azure_provider(settings.azure_endpoint, settings.azure_api_key, settings.azure_deployment,
                              settings.azure_api_version, settings.llm_cache_dir)
    raise ValueError(f"Unknown LLM provider: {name!r} (expected 'offline', 'groq' or 'azure')")
