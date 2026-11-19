"""LLM provider protocol and factory.

Providers only *propose*. Everything they return passes through deterministic validation before it
reaches the assurance graph (trust model: AI proposes, deterministic evidence verifies, humans approve).
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from hve_assurance.ai.schemas import CandidateCriterion, CandidateLink, ExtractionOutput, LinkText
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


def get_provider(name: str | None = None, settings: Settings | None = None) -> LLMProvider:
    settings = settings or load_settings()
    name = (name or settings.llm_provider).lower()
    if name == "offline":
        from hve_assurance.ai.offline import OfflineProvider

        return OfflineProvider()
    if name == "azure":
        raise NotImplementedError("Azure provider is implemented in build step 8")
    raise ValueError(f"Unknown LLM provider: {name!r} (expected 'offline' or 'azure')")
