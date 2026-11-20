"""Agent runtime and the requirements-analyst agent.

Agents propose; the runtime bounds them (step and tool-call budgets), validates every tool argument and
the final submission, and records a full trace. What the analyst submits is verified like first-pass
extraction output and stays proposed-for-review.
"""

import json
from hve_assurance.config import load_settings
from types import SimpleNamespace

import pytest

from hve_assurance.agents.requirements_analyst import RequirementsAnalyst, integrate
from hve_assurance.agents.runtime import LLMBrain, ScriptedBrain, brain_for
from hve_assurance.ai.extraction import ExtractionResult, extract_requirements
from hve_assurance.ai.offline import OfflineProvider
from hve_assurance.models import Classification, ReviewStatus

OFFLINE = OfflineProvider()
DROPPED = {"REQ-018", "REQ-019"}


@pytest.fixture
def lossy(brd_doc) -> ExtractionResult:
    """A first pass that missed two explicit requirements and every derived one (like a weak LLM pass)."""
    full = extract_requirements(brd_doc, OFFLINE)
    keep = [r for r in full.requirements if r.id not in DROPPED and not r.id.startswith("REQ-X-")]
    return ExtractionResult(requirements=keep, findings=[])


def _ids(result):
    return {r.id for r in result.requirements}


# ----------------------------------------------------------------------------- offline (scripted) brain


def test_offline_agent_recovers_missed_requirements(brd_doc, lossy, ground_truth):
    before = _ids(lossy)
    agent = RequirementsAnalyst(brd_doc, lossy)
    run = agent.run("complete the list", ScriptedBrain(agent.policy))
    assert run.status == "completed" and run.brain == "offline-policy"
    added = integrate(brd_doc, lossy, run.output, OFFLINE, run.id, "T")

    expected = {r["id"] or r["expected_id"] for r in ground_truth["requirements"]}
    assert _ids(lossy) == expected                       # complete again
    assert set(added) == expected - before
    assert DROPPED <= set(added)
    by_id = {r.id: r for r in lossy.requirements}
    assert [c.id for c in by_id["REQ-018"].acceptance_criteria] == ["AC-018-01", "AC-018-02"]
    for rid in added:
        rv = by_id[rid]
        assert rv.review_status == ReviewStatus.PROPOSED            # never auto-approved
        assert rv.classification != Classification.AI_PROPOSED         # quote verified against the source
        assert any("requirements-analyst agent" in w for w in rv.warnings)
    tools = [s.tool for s in run.steps if s.kind == "tool_call"]
    assert tools[0] == "completeness_check" and "verify_quote" in tools and "read_section" in tools


def test_offline_agent_adds_nothing_when_extraction_is_complete(brd_doc):
    full = extract_requirements(brd_doc, OFFLINE)
    agent = RequirementsAnalyst(brd_doc, full)
    run = agent.run("complete the list", ScriptedBrain(agent.policy))
    assert run.status == "completed" and run.output["requirements"] == [] and run.tool_calls == 2   # check + submit
    assert integrate(brd_doc, full, run.output, OFFLINE, run.id, "T") == []


def test_brain_selection():
    assert isinstance(brain_for(OFFLINE, lambda: iter(())), ScriptedBrain)


# ----------------------------------------------------------------------------- LLM brain (fake tool-calling client)


class ToolCallingClient:
    """Plays back a fixed list of assistant turns; records every request."""

    def __init__(self, turns):
        self.turns, self.requests = list(turns), []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.requests.append(json.loads(json.dumps(kw)))
        if not self.turns:
            raise AssertionError("unexpected extra LLM call")
        turn = self.turns.pop(0)
        if isinstance(turn, Exception):
            raise turn
        content, calls = turn
        tcs = [SimpleNamespace(id=f"c{i}-{len(self.requests)}", function=SimpleNamespace(name=n, arguments=json.dumps(a)))
               for i, (n, a) in enumerate(calls)]
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content, tool_calls=tcs or None))],
                               usage=SimpleNamespace(total_tokens=100))




def _req019_quote(brd_doc):
    line = next(ln for ln in brd_doc.text.splitlines() if "REQ-019" in ln)
    return line.split(":", 1)[1].replace("**", "").strip()


def test_llm_brain_tool_loop_trace_and_cache(brd_doc, lossy, tmp_path):
    quote = _req019_quote(brd_doc)
    turns = [
        ("I will check completeness first.", [("completeness_check", {})]),
        ("", [("verify_quote", {"quote": quote})]),
        ("Verified.", [("submit", {"requirements": [{"requirement_id": None, "quote": quote}],
                                   "notes": "REQ-019 was missing"})]),     # ID left out: read back from the source
    ]
    client = ToolCallingClient(turns)
    agent = RequirementsAnalyst(brd_doc, lossy)
    run = agent.run("complete the list", LLMBrain(client, "m", "groq", tmp_path))
    assert run.status == "completed", [s.as_dict() for s in run.steps]
    assert run.llm_calls == 3 and run.tool_calls == 3 and run.tokens == 300 and run.brain == "groq/m"
    # every request offered the tools (incl. submit) with strict schemas, and carried previous tool results
    names = [t["function"]["name"] for t in client.requests[0]["tools"]]
    assert names[-1] == "submit" and "completeness_check" in names
    last = client.requests[-1]["messages"]
    assert [m["role"] for m in last].count("tool") == 2
    assert json.loads(last[3]["content"])["missing_explicit_ids"]           # completeness result reached the model
    assert [s.kind for s in run.steps][:2] == ["reasoning", "tool_call"]

    added = integrate(brd_doc, lossy, run.output, OFFLINE, run.id, "T")
    assert added == ["REQ-019"]
    assert [c.id for c in lossy.requirements[-1].acceptance_criteria] == ["AC-019-01"]   # read from the source

    # identical inputs -> served from the cache, no calls
    again = RequirementsAnalyst(brd_doc, ExtractionResult(requirements=list(lossy.requirements[:-1]), findings=[]))
    rerun = again.run("complete the list", LLMBrain(ToolCallingClient([]), "m", "groq", tmp_path))
    assert rerun.status == "completed" and rerun.llm_calls == 0 and rerun.cache_hits == 3


def test_unknown_tool_bad_args_and_invalid_submit_are_returned_to_the_model(brd_doc, lossy):
    turns = [
        ("", [("delete_requirement", {"id": "REQ-014"})]),          # no such tool - agents cannot write
        ("", [("read_section", {"wrong": 1})]),                     # invalid arguments
        ("", [("submit", {"requirements": "none"})]),               # invalid submission
        ("", [("submit", {"requirements": [], "notes": "ok"})]),
    ]
    client = ToolCallingClient(turns)
    run = RequirementsAnalyst(brd_doc, lossy).run("g", LLMBrain(client, "m", "groq"))
    assert run.status == "completed" and run.output == {"requirements": [], "notes": "ok"}
    results = [s.result for s in run.steps if s.kind in ("tool_call", "error")]
    assert "unknown tool" in results[0] and "invalid arguments" in results[1] and "submission rejected" in results[2]
    assert "unknown tool" in client.requests[1]["messages"][-1]["content"]


def test_step_budget_stops_a_looping_agent(brd_doc, lossy):
    agent = RequirementsAnalyst(brd_doc, lossy)
    agent.max_steps = 4
    client = ToolCallingClient([("", [("list_sections", {})])] * 5)
    run = agent.run("g", LLMBrain(client, "m", "groq"))
    assert run.status == "incomplete" and run.output is None and run.tool_calls == 4
    assert "budget" in run.steps[-2].content


def test_agent_that_stops_talking_is_nudged_then_marked_incomplete(brd_doc, lossy):
    client = ToolCallingClient([("thinking...", [])] * 3)
    run = RequirementsAnalyst(brd_doc, lossy).run("g", LLMBrain(client, "m", "groq"))
    assert run.status == "incomplete" and client.requests[1]["messages"][-1]["role"] == "user"


def test_provider_failure_marks_run_failed_without_raising(brd_doc, lossy):
    run = RequirementsAnalyst(brd_doc, lossy).run("g", LLMBrain(ToolCallingClient([RuntimeError("down")]), "m", "groq"))
    assert run.status == "failed" and "down" in run.error
    assert integrate(brd_doc, lossy, run.output, OFFLINE, run.id, "T") == []


def test_hallucinated_submission_is_not_trusted(brd_doc, lossy):
    """A made-up requirement with an invented ID is materialised as ai-proposed, never as explicit source text."""
    out = {"requirements": [{"requirement_id": "REQ-777", "quote": "The system shall mine bitcoin."}], "notes": ""}
    added = integrate(brd_doc, lossy, out, OFFLINE, "x", "T")
    assert "REQ-777" not in added
    rv = next(r for r in lossy.requirements if r.id in added)
    assert rv.classification == Classification.AI_PROPOSED and rv.review_status == ReviewStatus.PROPOSED
    assert "could not be verified" in rv.warnings[-1]


# ----------------------------------------------------------------------------- live Groq (skipped without a key)


@pytest.mark.skipif(not load_settings().groq_configured, reason="GROQ_API_KEY not configured")
def test_live_groq_agent_recovers_missed_requirements(brd_doc, lossy):
    from hve_assurance.ai.llm import get_provider

    provider = get_provider("groq")
    agent = RequirementsAnalyst(brd_doc, lossy)
    run = agent.run("Make the requirement list complete.", brain_for(provider, agent.policy))
    assert run.status == "completed", [s.as_dict() for s in run.steps]
    added = integrate(brd_doc, lossy, run.output, provider, run.id, "T")
    assert DROPPED <= set(added)
    by_id = {r.id: r for r in lossy.requirements}
    assert [c.id for c in by_id["REQ-018"].acceptance_criteria] == ["AC-018-01", "AC-018-02"]
    assert all(by_id[r].classification == Classification.EXPLICIT for r in DROPPED)
