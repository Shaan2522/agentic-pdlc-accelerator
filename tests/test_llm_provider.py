"""OpenAI-compatible provider (Groq / Azure) against a fake client - no network, no key needed.

A live smoke test runs only when GROQ_API_KEY is configured.
"""

import json
import os
from types import SimpleNamespace

import httpx
import openai
import pytest

from hve_assurance.ai.extraction import extract_requirements
from hve_assurance.ai.openai_compat import OpenAICompatibleProvider
from hve_assurance.ai.schema_adapter import to_strict
from hve_assurance.ai.schemas import ExtractionOutput, LinkText, QualityOutput
from hve_assurance.assurance.quality import assess
from hve_assurance.config import load_settings
from hve_assurance.models import Classification, ReviewStatus, RequirementVersion


# ---------------------------------------------------------------- schema adapter


def _check_strict(node):
    if isinstance(node, dict):
        if "properties" in node:
            assert node["additionalProperties"] is False
            assert set(node["required"]) == set(node["properties"])
        assert not {"default", "title", "format", "minimum", "maximum"} & set(node)
        for v in node.values():
            _check_strict(v)
    elif isinstance(node, list):
        for v in node:
            _check_strict(v)


@pytest.mark.parametrize("model", [ExtractionOutput, QualityOutput])
def test_strict_schema_rules(model):
    _check_strict(to_strict(model))


def test_nullability_follows_the_pydantic_type():
    req = to_strict(ExtractionOutput)["$defs"]["CandidateRequirement"]["properties"]
    assert "null" in req["requirement_id"]["type"]                  # str | None -> nullable (still required)
    assert "null" not in json.dumps(req["statement"])                # required str stays non-null
    assert "null" not in json.dumps(req["req_type"])                 # has a default, but None is invalid
    issue = to_strict(QualityOutput)["$defs"]["QualityIssue"]["properties"]
    assert None not in issue["severity"]["enum"]


# ---------------------------------------------------------------- fake client


def _resp(content: str):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])


def _error(cls, status: int, message: str, headers=None):
    request = httpx.Request("POST", "https://api.example/v1/chat/completions")
    response = httpx.Response(status, request=request, headers=headers or {},
                              json={"error": {"message": message, "type": "invalid_request_error"}})
    return cls(message, response=response, body=None)


class FakeClient:
    """Replays scripted responses; records every request."""

    def __init__(self, script):
        self.script = list(script)
        self.requests = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.requests.append(kwargs)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return _resp(item)


def _provider(script):
    client = FakeClient(script)
    return OpenAICompatibleProvider(client, "openai/gpt-oss-120b", "groq"), client


GOOD = json.dumps({"reviews": [{"requirement_id": "REQ-1", "issues": [], "clarifying_questions": [],
                                "suggested_rewrite": None}]})


def test_uses_strict_json_schema_first():
    p, client = _provider([GOOD])
    out = p.structured(QualityOutput, "review", "t")
    assert out.reviews[0].requirement_id == "REQ-1"
    fmt = client.requests[0]["response_format"]
    assert fmt["type"] == "json_schema" and fmt["json_schema"]["strict"] is True
    assert client.requests[0]["model"] == "openai/gpt-oss-120b"


def test_falls_back_to_json_mode_when_structured_outputs_rejected():
    p, client = _provider([_error(openai.BadRequestError, 400, "response_format json_schema is not supported"), GOOD])
    assert p.structured(QualityOutput, "review", "t") is not None
    assert client.requests[1]["response_format"] == {"type": "json_object"}
    assert "JSON Schema" in client.requests[1]["messages"][-1]["content"]
    client.script.append(GOOD)
    p.structured(QualityOutput, "again", "t")                          # remembers: JSON mode from now on
    assert client.requests[2]["response_format"] == {"type": "json_object"}


def test_invalid_json_is_retried_once_then_given_up_without_inventing():
    p, client = _provider(['{"reviews": [{"requirement_id": 5}]}', GOOD])
    assert p.structured(QualityOutput, "review", "t").reviews[0].requirement_id == "REQ-1"
    assert "invalid" in client.requests[1]["messages"][-1]["content"]

    p2, _ = _provider(["not json", "still not json"])
    assert p2.structured(QualityOutput, "review", "t") is None
    assert p2.warnings and "invalid JSON after retry" in p2.warnings[0]


def test_api_errors_become_warnings(monkeypatch):
    monkeypatch.setattr("hve_assurance.ai.openai_compat.time.sleep", lambda s: None)
    rate = _error(openai.RateLimitError, 429, "rate limited", {"retry-after": "1"})
    p, client = _provider([rate, GOOD])
    assert p.structured(QualityOutput, "review", "t") is not None          # retried after 429
    p2, _ = _provider([_error(openai.AuthenticationError, 401, "invalid api key")])
    assert p2.structured(QualityOutput, "review", "t") is None
    assert "401" in p2.warnings[0]


def test_llm_extraction_still_goes_through_verification(brd_doc):
    answer = {"requirements": [
        {"requirement_id": "REQ-014", "statement": "The customer shall upload KYC documents in PDF format with a "
         "maximum file size of 5 MB per file.", "req_type": "functional", "source_section": "4.3 Document Upload",
         "source_quote": "The customer shall upload KYC documents in PDF format with a maximum file size of 5 MB per file.",
         "classification": "explicit", "confidence": 0.97, "acceptance_criteria": []},
        {"requirement_id": "REQ-777", "statement": "Uploads are virus-free forever.", "req_type": "security",
         "source_section": None, "source_quote": "The system guarantees virus-free uploads forever.",
         "classification": "explicit", "confidence": 0.9, "acceptance_criteria": []}]}
    criteria = json.dumps({"criteria": [{"criterion_id": None, "text": "x", "kind": "positive", "origin": "generated",
                                         "source_quote": None}]})
    from hve_assurance.ai.openai_compat import document_chunks

    empty = json.dumps({"requirements": []})                      # one call per chunk; answer in the first
    p, _ = _provider([json.dumps(answer)] + [empty] * (len(document_chunks(brd_doc)) - 1) + [criteria, criteria])
    res = extract_requirements(brd_doc, p).by_id()
    assert res["REQ-014"].classification == Classification.EXPLICIT and res["REQ-014"].source_pointer.line_start == 53
    hallucinated = [r for r in res.values() if r.statement.startswith("Uploads are virus-free")][0]
    assert hallucinated.classification == Classification.AI_PROPOSED and hallucinated.id.startswith("REQ-X-")
    assert all(r.review_status == ReviewStatus.PROPOSED for r in res.values())


def test_ai_quality_review_is_merged_and_labelled():
    review = json.dumps({"reviews": [
        {"requirement_id": "REQ-1", "issues": [{"rule": "ambiguous-scope", "severity": "low", "evidence": "documents",
                                               "message": "Which documents?"}],
         "clarifying_questions": ["Which document types?"], "suggested_rewrite": "Upload <N> MB PDFs."},
        {"requirement_id": "REQ-NOT-REAL", "issues": [], "clarifying_questions": [], "suggested_rewrite": None}]})
    p, _ = _provider([review])
    rv = RequirementVersion(id="REQ-1", statement="Customers upload documents quickly.")
    (q,) = assess([rv], p)
    assert {i.source for i in q.issues} == {"rule", "ai"}
    assert q.suggested_rewrite == "Upload <N> MB PDFs." and "groq" in q.sources
    assert "Which document types?" in q.questions


@pytest.mark.skipif(not load_settings().groq_configured, reason="GROQ_API_KEY not configured")
def test_live_groq_quality_review():          # pragma: no cover - network
    from hve_assurance.ai.llm import get_provider

    p = get_provider("groq")
    reviews = p.assess_quality([LinkText(id="REQ-1", text="The system should upload documents quickly.")])
    assert p.warnings == [], p.warnings
    assert reviews and reviews[0].requirement_id == "REQ-1" and reviews[0].issues


def test_unconfigured_groq_raises_clear_error(monkeypatch):
    from hve_assurance.ai.llm import get_provider
    from hve_assurance.config import Settings

    with pytest.raises(ValueError, match="GROQ_API_KEY"):
        get_provider("groq", Settings())
    assert os.environ.get("HVE_LLM_PROVIDER", "offline") in {"offline", "groq", "azure"}
