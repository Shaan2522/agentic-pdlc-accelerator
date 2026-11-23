"""LLM provider for OpenAI-compatible chat APIs: Groq now, Azure OpenAI later (same code path).

Structured-output fallback chain (plan item #10):
1. ``response_format`` json_schema with ``strict: true`` (schema made strict by ``schema_adapter``).
2. If the API rejects structured outputs for this model -> JSON object mode with the schema in the prompt.
3. If the JSON does not validate against the pydantic model -> retry once with the validation error appended.
4. Still invalid -> record a warning and return nothing. Results are never invented.

Every successful answer is still only a proposal: ``ai.extraction`` / ``ai.linking`` verify it.
"""

from __future__ import annotations

import hashlib
import json
import os
import logging
import time
from pathlib import Path
from typing import Any, TypeVar

import openai
from pydantic import BaseModel, ValidationError

from hve_assurance.ai import prompts
from hve_assurance.ai.schema_adapter import response_format, to_strict
from hve_assurance.ai.schemas import (
    CandidateCriterion,
    CandidateLink,
    CriteriaOutput,
    ExtractionOutput,
    ImpactExplanationOutput,
    LinkOutput,
    LinkText,
    QualityOutput,
    QualityReview,
)
from hve_assurance.ingest.brd_parser import BRDDocument

log = logging.getLogger("hve_assurance.llm")
T = TypeVar("T", bound=BaseModel)
MAX_DOC_CHARS = 14_000
LINK_BATCH = 30
RATE_LIMIT_RETRIES = 2


class OpenAICompatibleProvider:
    link_source = "semantic"

    def __init__(self, client: Any, model: str, name: str, cache_dir: Path | None = None):
        self.client = client
        self.model = model
        self.name = name
        self.warnings: list[str] = []
        self.calls = 0              # real API calls
        self.cache_hits = 0
        self.cache_dir = cache_dir
        self._structured_supported = True

    # ------------------------------------------------------------------ response cache
    # Only answers that validated against their schema are cached, keyed by model + messages + format,
    # so re-ingesting unchanged inputs costs no tokens and a bad answer is never replayed.
    def _cache_path(self, model: type[BaseModel], messages: list[dict]) -> Path | None:
        if self.cache_dir is None:
            return None
        key = hashlib.sha256(json.dumps({"provider": self.name, "model": self.model, "schema": model.__name__,
                                         "messages": messages}, sort_keys=True).encode("utf-8")).hexdigest()
        return self.cache_dir / f"{key}.json"

    # ------------------------------------------------------------------ transport
    def _create(self, messages: list[dict], fmt: dict) -> str:
        for attempt in range(RATE_LIMIT_RETRIES + 1):
            try:
                self.calls += 1
                resp = self.client.chat.completions.create(model=self.model, messages=messages, temperature=0,
                                                           response_format=fmt)
                return resp.choices[0].message.content or ""
            except openai.RateLimitError as exc:
                if attempt == RATE_LIMIT_RETRIES:
                    raise
                wait = _retry_after(exc)
                log.warning("%s rate limited; retrying in %.1fs", self.name, wait)
                time.sleep(wait)
        raise RuntimeError("unreachable")

    def structured(self, model: type[T], user: str, task: str) -> T | None:
        """Ask for ``model``-shaped JSON using the fallback chain. Returns None on failure."""
        messages = [{"role": "system", "content": prompts.SYSTEM_BASE}, {"role": "user", "content": user}]
        cache = self._cache_path(model, messages)
        if cache is not None and cache.exists():
            try:
                self.cache_hits += 1
                return model.model_validate_json(cache.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                cache.unlink(missing_ok=True)
        result = self._structured_uncached(model, messages, task)
        if result is not None and cache is not None:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(result.model_dump_json(), encoding="utf-8")
        return result

    def _structured_uncached(self, model: type[T], messages: list[dict], task: str) -> T | None:
        try:
            raw = self._call_structured(model, messages)
        except openai.APIStatusError as exc:
            self.warnings.append(f"{self.name} {task}: API error {exc.status_code}: {_short(exc)}")
            return None
        except openai.APIConnectionError as exc:
            self.warnings.append(f"{self.name} {task}: connection failed: {_short(exc)}")
            return None
        for attempt in (1, 2):
            try:
                return model.model_validate(json.loads(raw))
            except (json.JSONDecodeError, ValidationError) as exc:
                if attempt == 2:
                    self.warnings.append(f"{self.name} {task}: invalid JSON after retry: {_short(exc)}")
                    return None
                retry = messages + [{"role": "assistant", "content": raw[:4000]},
                                    {"role": "user", "content": f"The JSON was invalid: {_short(exc)}. "
                                                                "Return corrected JSON only, matching the schema."}]
                try:
                    raw = self._call_structured(model, retry)
                except openai.APIError as exc2:
                    self.warnings.append(f"{self.name} {task}: retry failed: {_short(exc2)}")
                    return None
        return None

    def _call_structured(self, model: type[BaseModel], messages: list[dict]) -> str:
        if self._structured_supported:
            try:
                return self._create(messages, response_format(model))
            except openai.BadRequestError as exc:
                text = _short(exc).lower()
                if any(k in text for k in ("response_format", "json_schema", "structured", "not supported", "strict")):
                    log.warning("%s: structured outputs rejected (%s); falling back to JSON mode", self.name, text)
                    self._structured_supported = False
                elif "does not match the expected schema" in text:
                    return "{}"          # best-effort mismatch -> validation retry path
                else:
                    raise
        schema = json.dumps(to_strict(model))
        json_messages = [messages[0], *messages[1:-1],
                         {"role": "user", "content": f"{messages[-1]['content']}\n\nRespond with a JSON object "
                                                     f"that validates against this JSON Schema:\n{schema}"}]
        return self._create(json_messages, {"type": "json_object"})

    # ------------------------------------------------------------------ provider protocol
    def extract_requirements(self, document: BRDDocument) -> ExtractionOutput:
        """Section-by-section extraction: one large call lets a model stop early (it returned 6 of 10
        requirements in the first Groq evaluation); small, complete tasks keep recall up. Quotes are still
        verified against the whole document by ai.extraction."""
        merged = ExtractionOutput()
        for n, chunk in enumerate(document_chunks(document, chunk_chars()), 1):
            out = self.structured(ExtractionOutput, prompts.EXTRACT.format(path=document.path, text=chunk),
                                  f"extraction of {document.path} (part {n})")
            if out:
                merged.requirements.extend(out.requirements)
        return merged

    def generate_criteria(self, statement: str, req_type: str) -> list[CandidateCriterion]:
        out = self.structured(CriteriaOutput, prompts.GENERATE_CRITERIA.format(statement=statement, req_type=req_type),
                              "criteria generation")
        return out.criteria if out else []

    def recommend_links(self, sources: list[LinkText], targets: list[LinkText], purpose: str) -> list[CandidateLink]:
        if not sources or not targets:
            return []
        target_text = "\n".join(f"- {t.id}: {t.text}" for t in targets)
        results: list[CandidateLink] = []
        for i in range(0, len(sources), LINK_BATCH):
            batch = sources[i:i + LINK_BATCH]
            src_text = "\n".join(f"- {s.id}: {s.text}" for s in batch)
            out = self.structured(LinkOutput, prompts.RECOMMEND_LINKS.format(purpose=purpose, sources=src_text,
                                                                             targets=target_text),
                                  f"link recommendation ({purpose})")
            if out:
                seen = set()
                for link in out.links:            # at most one target per source, as instructed
                    if link.source_id not in seen:
                        seen.add(link.source_id)
                        results.append(link)
        return results

    def assess_quality(self, items: list[LinkText]) -> list[QualityReview]:
        if not items:
            return []
        out = self.structured(QualityOutput, prompts.QUALITY.format(
            items="\n".join(f"- {i.id}: {i.text}" for i in items)), "quality review")
        return out.reviews if out else []

    def explain_impact(self, change: str, items: list[LinkText]) -> dict[str, str]:
        if not items:
            return {}
        listing = "\n".join(f"- {i.id}: {i.text}" for i in items)
        out = self.structured(ImpactExplanationOutput, prompts.EXPLAIN_IMPACT.format(change=change, items=listing),
                              "impact explanation")
        keys = {i.id for i in items}
        return {e.key: e.explanation for e in (out.explanations if out else []) if e.key in keys}


CHUNK_CHARS = 1200


def chunk_chars() -> int:
    """Extraction chunk size. ``HVE_EXTRACTION_CHUNK_CHARS=100000`` reproduces single-call extraction
    (cheaper, lower recall - the requirements-analyst agent then has to close the gaps)."""
    try:
        return max(200, int(os.environ.get("HVE_EXTRACTION_CHUNK_CHARS", CHUNK_CHARS)))
    except ValueError:
        return CHUNK_CHARS


def document_chunks(document: BRDDocument, max_chars: int = CHUNK_CHARS) -> list[str]:
    """Split a document into chunks of whole leaf sections (each keeps its heading path for context)."""
    lines = document.text.splitlines()
    starts = sorted({s.line_start for s in document.sections})
    if not starts:
        return [document.text[i:i + MAX_DOC_CHARS] for i in range(0, len(document.text), MAX_DOC_CHARS)] or [""]
    spans = [(1, starts[0] - 1)] if starts[0] > 1 else []
    spans += [(a, (starts[i + 1] - 1) if i + 1 < len(starts) else len(lines)) for i, a in enumerate(starts)]
    chunks, current = [], ""
    for a, b in spans:
        sec = document.section_at(a)
        context = " > ".join(sec.path[:-1]) if sec and len(sec.path) > 1 else ""
        body = "\n".join(lines[a - 1:b]).strip()
        if not body:
            continue
        piece = (f"[Context: {context}]\n" if context else "") + body
        if current and len(current) + len(piece) > max_chars:
            chunks.append(current)
            current = ""
        current = f"{current}\n\n{piece}" if current else piece
    if current:
        chunks.append(current)
    return chunks


def _retry_after(exc: Exception) -> float:
    try:
        return min(20.0, float(exc.response.headers.get("retry-after", "2")))  # type: ignore[attr-defined]
    except Exception:
        return 2.0


def _short(exc: Exception) -> str:
    return str(exc).replace("\n", " ")[:300]


def groq_provider(api_key: str, model: str, base_url: str, cache_dir: Path | None = None) -> OpenAICompatibleProvider:
    client = openai.OpenAI(api_key=api_key, base_url=base_url, timeout=90.0, max_retries=1)
    return OpenAICompatibleProvider(client, model, name="groq", cache_dir=cache_dir)


def azure_client(endpoint: str, api_key: str, api_version: str):
    """Client for either Azure endpoint style.

    * ``https://<resource>.openai.azure.com/openai/v1/`` (Azure OpenAI v1 API): the standard OpenAI client with
      that base URL; no api-version.
    * ``https://<resource>.openai.azure.com/`` (classic, versioned): ``AzureOpenAI`` with ``api_version``.
      Any path pasted after the host (e.g. a full deployments URL) is ignored: the client builds it.
    """
    from urllib.parse import urlparse

    u = urlparse(endpoint.strip())
    origin = f"{u.scheme or 'https'}://{u.netloc}"
    if u.path.rstrip("/").endswith("/openai/v1"):
        return openai.OpenAI(base_url=f"{origin}/openai/v1/", api_key=api_key, timeout=90.0, max_retries=1)
    return openai.AzureOpenAI(azure_endpoint=origin, api_key=api_key, api_version=api_version, timeout=90.0,
                              max_retries=1)


def azure_provider(endpoint: str, api_key: str, deployment: str, api_version: str,
                   cache_dir: Path | None = None) -> OpenAICompatibleProvider:
    client = azure_client(endpoint, api_key, api_version)
    return OpenAICompatibleProvider(client, deployment, name="azure", cache_dir=cache_dir)
