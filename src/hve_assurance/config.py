"""Environment-driven settings (read from the process environment and an optional .env file)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

def _repo_root() -> Path:
    """Project root (datasets, web/dist, .workspace). HVE_ROOT wins; a source checkout is detected next to the
    package; otherwise (non-editable install, e.g. the Docker image) the working directory is used."""
    if os.environ.get("HVE_ROOT"):
        return Path(os.environ["HVE_ROOT"]).resolve()
    checkout = Path(__file__).resolve().parents[2]
    return checkout if (checkout / "pyproject.toml").exists() else Path.cwd().resolve()


REPO_ROOT = _repo_root()


@dataclass(frozen=True)
class Settings:
    llm_provider: str = "offline"
    azure_endpoint: str | None = None
    azure_api_key: str | None = None
    azure_deployment: str | None = None
    azure_api_version: str = "2024-10-21"
    groq_api_key: str | None = None
    groq_model: str = "openai/gpt-oss-120b"
    groq_base_url: str = "https://api.groq.com/openai/v1"
    llm_cache_dir: Path | None = None
    graph_backend: str = "memory"
    neo4j_uri: str | None = None
    neo4j_user: str = "neo4j"
    neo4j_password: str | None = None

    @property
    def azure_configured(self) -> bool:
        return bool(self.azure_endpoint and self.azure_api_key and self.azure_deployment)

    @property
    def groq_configured(self) -> bool:
        return bool(self.groq_api_key)

    def available_providers(self) -> list[str]:
        return ["offline"] + (["groq"] if self.groq_configured else []) + (["azure"] if self.azure_configured else [])


def load_settings(env_file: Path | None = None) -> Settings:
    load_dotenv(env_file or REPO_ROOT / ".env", override=False)
    e = os.environ.get
    return Settings(
        llm_provider=e("HVE_LLM_PROVIDER", "offline").lower(),
        azure_endpoint=e("AZURE_OPENAI_ENDPOINT") or None,
        azure_api_key=e("AZURE_OPENAI_API_KEY") or None,
        azure_deployment=e("AZURE_OPENAI_DEPLOYMENT") or None,
        azure_api_version=e("AZURE_OPENAI_API_VERSION", "2024-10-21"),
        groq_api_key=e("GROQ_API_KEY") or None,
        groq_model=e("GROQ_MODEL") or "openai/gpt-oss-120b",
        groq_base_url=e("GROQ_BASE_URL") or "https://api.groq.com/openai/v1",
        # LLM response cache (validated answers only); HVE_LLM_CACHE=off disables it
        llm_cache_dir=None if e("HVE_LLM_CACHE", "on").lower() in ("off", "0", "false")
        else Path(e("HVE_LLM_CACHE_DIR") or REPO_ROOT / ".workspace" / "llm-cache"),
        graph_backend=e("HVE_GRAPH_BACKEND", "memory").lower(),
        # local-dev defaults match docker-compose.yml; override in .env for anything else
        neo4j_uri=e("NEO4J_URI") or "bolt://localhost:7687",
        neo4j_user=e("NEO4J_USER", "neo4j"),
        neo4j_password=e("NEO4J_PASSWORD") or "hveassurance",
    )
