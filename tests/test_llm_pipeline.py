"""The full pipeline through the OpenAI-compatible provider (Groq / Azure code path) with a scripted client.

The fake client answers like an LLM would - including a hallucinated requirement, an invented link
target and an invented impact item - and the tests prove deterministic verification still holds on
every path an LLM touches. No network, no key.
"""

import json
import re
from types import SimpleNamespace

import pytest

from hve_assurance.ai.offline import OfflineProvider
from hve_assurance.ai.openai_compat import OpenAICompatibleProvider
from hve_assurance.ai.schemas import LinkText
from hve_assurance.graph.memory_store import MemoryGraphStore
from hve_assurance.ingest.brd_parser import parse_markdown
from hve_assurance.models import Classification, LinkStatus
from hve_assurance.pipeline import analyse, apply_change, ingest_and_extract, ingest_repository

OFFLINE = OfflineProvider()


def _listing(block: str) -> list[LinkText]:
    return [LinkText(id=m.group(1), text=m.group(2)) for m in re.finditer(r"^- (\S+): (.*)$", block, re.M)]


class LLMLikeClient:
    """Routes on the requested schema name and produces plausible answers (plus deliberate mistakes)."""

    def __init__(self):
        self.requests = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.requests.append(kw)
        if kw.get("tools"):                      # an agent turn: nothing more to add -> submit at once
            call = SimpleNamespace(id="call_1", function=SimpleNamespace(
                name="submit", arguments=json.dumps({"requirements": [], "notes": "nothing missing"})))
            return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="", tool_calls=[call]))],
                                   usage=SimpleNamespace(total_tokens=10))
        schema = kw["response_format"]["json_schema"]["name"]
        prompt = kw["messages"][-1]["content"]
        answer = getattr(self, f"_{schema}")(prompt)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(answer)))])

    def _ExtractionOutput(self, prompt):
        path = re.search(r"Document path: (\S+)", prompt).group(1)
        text = re.search(r"<document>\n(.*)\n</document>", prompt, re.S).group(1)
        out = OFFLINE.extract_requirements(parse_markdown(text, path)).model_dump()
        out["requirements"].append({            # hallucination: plausible, but not in the BRD
            "requirement_id": "REQ-099", "statement": "Uploads must be virus-scanned twice.", "req_type": "security",
            "source_section": "4.4 Malware Scanning", "source_quote": "Every upload is scanned twice by two engines.",
            "classification": "explicit", "confidence": 0.9, "acceptance_criteria": []})
        return out

    def _CriteriaOutput(self, prompt):
        stmt = re.search(r"Requirement \([^)]*\): (.*)", prompt).group(1)
        return {"criteria": [c.model_dump() for c in OFFLINE.generate_criteria(stmt, "functional")]}

    def _LinkOutput(self, prompt):
        sources = _listing(prompt.split("SOURCES:")[1].split("TARGETS:")[0])
        targets = _listing(prompt.split("TARGETS:")[1])
        links = [link.model_dump() for link in OFFLINE.recommend_links(sources, targets, "x")]
        if sources:                              # invented target ID must be dropped by linking
            links.append({"source_id": sources[0].id, "target_id": "AC-404-99", "score": 0.99, "rationale": "made up"})
        return {"links": links}

    def _QualityOutput(self, prompt):
        items = _listing(prompt.split("REQUIREMENTS:")[1])
        return {"reviews": [{"requirement_id": i.id, "issues": [
            {"rule": "ambiguous-scope", "severity": "low", "evidence": None, "message": "Scope could be sharper."}],
            "clarifying_questions": [], "suggested_rewrite": None} for i in items[:2]]}

    def _ImpactExplanationOutput(self, prompt):
        items = _listing(prompt.split("ITEMS:")[1])
        return {"explanations": [{"key": items[0].id, "explanation": "The limit changed."},
                                 {"key": "CODE:invented.py", "explanation": "not a real item"}]}


@pytest.fixture
def llm_run(dataset, tmp_path):
    client = LLMLikeClient()
    provider = OpenAICompatibleProvider(client, "openai/gpt-oss-120b", "groq", cache_dir=tmp_path / "cache")
    store = MemoryGraphStore()
    run = ingest_and_extract(dataset, provider, store, "LLM")
    ingest_repository(run, dataset / "repo", provider, store, "LLM")
    analyse(run, provider)
    return run, store, provider, client


def test_llm_extraction_is_verified(llm_run, ground_truth):
    run, _, provider, _ = llm_run
    by_id = {r.id: r for r in run.extraction.requirements}
    for r in ground_truth["requirements"]:
        rv = by_id[r["id"] or r["expected_id"]]
        assert rv.classification == Classification.EXPLICIT and rv.source_pointer.line_start == r["line_start"]
    fake = [r for r in run.extraction.requirements if r.statement.startswith("Uploads must be virus-scanned twice")]
    assert len(fake) == 1 and fake[0].classification == Classification.AI_PROPOSED
    assert fake[0].id.startswith("REQ-X-")                               # invented REQ-099 not trusted
    assert any(f.kind == "missing-source-evidence" for f in run.findings)
    assert provider.warnings == []


def test_llm_links_are_proposed_semantic_and_invented_targets_dropped(llm_run):
    run, _, _, _ = llm_run
    semantic = [link for link in run.linking.links if link.link_source == "semantic"]
    assert semantic and all(link.status == LinkStatus.PROPOSED for link in semantic)
    assert not any("AC-404-99" in link.target_id for link in run.linking.links)


def test_llm_quality_and_impact_are_labelled_and_bounded(llm_run, dataset):
    run, store, provider, _ = llm_run
    ai_issues = [i for q in run.quality for i in q.issues if i.source == "ai"]
    assert len(ai_issues) == 2 and all("groq" in q.sources for q in run.quality if any(i.source == "ai" for i in q.issues))
    change = apply_change(run, store, dataset / "change_requests" / "CR-002.md", provider)
    items = change.impact.items
    assert items[0].explanation == "The limit changed." and items[0].explanation_source == "groq"
    assert not any(i.key == "CODE:invented.py" for i in items)


def test_structured_outputs_requested_strict_and_cached(dataset, tmp_path):
    client = LLMLikeClient()
    cache = tmp_path / "cache"
    first = OpenAICompatibleProvider(client, "openai/gpt-oss-120b", "groq", cache_dir=cache)
    store = MemoryGraphStore()
    ingest_and_extract(dataset, first, store, "C")
    assert first.calls > 0 and first.cache_hits == 0
    structured = [r for r in client.requests if "response_format" in r]
    assert structured and all(r["response_format"]["json_schema"]["strict"] is True for r in structured)

    second = OpenAICompatibleProvider(LLMLikeClient(), "openai/gpt-oss-120b", "groq", cache_dir=cache)
    ingest_and_extract(dataset, second, MemoryGraphStore(), "C")
    assert second.calls == 0 and second.cache_hits == first.calls        # unchanged input -> no tokens spent
    assert [r.status for r in ingest_and_extract(dataset, second, MemoryGraphStore(), "C").agent_runs] == ["completed"]


def test_azure_factory_builds_without_network(tmp_path):
    import openai

    from hve_assurance.ai.llm import get_provider
    from hve_assurance.config import Settings

    s = Settings(azure_endpoint="https://example-resource.openai.azure.com/", azure_api_key="test-key",
                 azure_deployment="gpt-4.1", azure_api_version="2024-10-21", llm_cache_dir=tmp_path)
    p = get_provider("azure", s)
    assert isinstance(p, OpenAICompatibleProvider) and p.name == "azure" and p.model == "gpt-4.1"
    assert isinstance(p.client, openai.AzureOpenAI)
    assert str(p.client.base_url).startswith("https://example-resource.openai.azure.com/openai/")
    # the Azure OpenAI v1 endpoint style uses the standard client with that base URL (no api-version)
    v1 = get_provider("azure", Settings(azure_endpoint="https://example-resource.openai.azure.com/openai/v1",
                                        azure_api_key="k", azure_deployment="gpt-4.1", azure_api_version="2024-10-21"))
    assert type(v1.client) is openai.OpenAI
    assert str(v1.client.base_url) == "https://example-resource.openai.azure.com/openai/v1/"
    # a full deployments URL pasted as the endpoint is reduced to the resource origin
    full = get_provider("azure", Settings(
        azure_endpoint="https://example-resource.openai.azure.com/openai/deployments/gpt-4.1/chat/completions",
        azure_api_key="k", azure_deployment="gpt-4.1", azure_api_version="2024-10-21"))
    assert str(full.client.base_url).startswith("https://example-resource.openai.azure.com/openai/")
    with pytest.raises(ValueError, match="AZURE_OPENAI"):
        get_provider("azure", Settings())


def test_document_chunks_cover_every_section_once(brd_doc):
    from hve_assurance.ai.openai_compat import document_chunks

    chunks = document_chunks(brd_doc)
    assert len(chunks) > 1 and all(len(c) <= 1500 for c in chunks)
    joined = "\n".join(chunks)
    for rid in ("REQ-010", "REQ-011", "REQ-014", "REQ-015", "REQ-016", "REQ-017", "REQ-018", "REQ-019"):
        assert joined.count(f"**{rid}**") == 1, rid                 # every requirement in exactly one chunk


def test_requirement_dropped_by_the_llm_is_reported(brd_doc):
    from hve_assurance.ai.extraction import extract_requirements

    class StopsEarly(OfflineProvider):                               # mimics the first live Groq run
        def extract_requirements(self, document):
            out = super().extract_requirements(document)
            out.requirements = out.requirements[:6]
            return out

    res = extract_requirements(brd_doc, StopsEarly())
    missed = sorted(f.artifact_ids[0] for f in res.findings if f.kind == "possible-missed-requirement")
    assert missed == ["REQ-018", "REQ-019"]                          # reported, not silently added
    assert {r.id for r in res.requirements}.isdisjoint(missed)
