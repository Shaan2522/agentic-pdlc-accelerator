"""Impact analyst agent: finds affected artifacts outside the trace graph, each backed by a verified citation.

Its additions are ``possible`` impact items with ``origin="agent"``; deterministic items are never removed or
re-categorised, and an addition that cannot be verified is dropped.
"""

import copy
import json
from types import SimpleNamespace

import pytest

from hve_assurance.agents.impact_analyst import ImpactAnalyst, old_value_patterns
from hve_assurance.agents.runtime import LLMBrain, ScriptedBrain
from hve_assurance.ai.offline import OfflineProvider
from hve_assurance.assurance.contradictions import extract_constraints
from hve_assurance.assurance.impact import analyse_impact
from hve_assurance.assurance.versioning import ChangeDiff, ConstraintChange, apply_change_request
from hve_assurance.graph.memory_store import MemoryGraphStore
from hve_assurance.ingest.cr_parser import parse_change_request
from hve_assurance.graph import mapping
from hve_assurance.pipeline import analyse, apply_change, ingest_and_extract, ingest_repository, resolve_repo

OFFLINE = OfflineProvider()


@pytest.fixture(scope="module")
def setup(dataset, ground_truth):
    """The change scenario up to the deterministic impact report (agent not yet run)."""
    store = MemoryGraphStore()
    run = ingest_and_extract(dataset, OFFLINE, store, "T")
    ingest_repository(run, resolve_repo(dataset), OFFLINE, store, "T")
    analyse(run, OFFLINE)
    sc = ground_truth["change_scenarios"][0]
    cr = parse_change_request(dataset / sc["change_request"], dataset)
    old = next(r for r in run.extraction.requirements if r.id == cr.requirement_id)
    new, diff = apply_change_request(old, cr)
    mapping.load_requirement(store, new, is_current=True)
    report = analyse_impact(store, diff, extract_constraints(run.repo, run.scan), OFFLINE)
    return SimpleNamespace(run=run, store=store, diff=diff, report=report, sc=sc)


def _agent(s, report=None):
    return ImpactAnalyst(s.store, s.diff, report or copy.deepcopy(s.report), s.run.repo, s.run.documents)


def test_offline_agent_finds_the_outside_graph_documents(setup):
    agent = _agent(setup)
    agent_run = agent.run("find more", ScriptedBrain(agent.policy))
    assert agent_run.status == "completed" and agent_run.brain == "offline-policy"
    reviewed = agent.review(agent_run.output, agent_run.id)
    expected = sorted(e["match"] for e in setup.sc["expected_impact"] if e.get("outside_graph"))
    assert sorted(i.title for i in reviewed["items"]) == expected and reviewed["dropped"] == []
    for i in reviewed["items"]:
        assert (i.category, i.origin, i.label, i.status) == ("possible", "agent", "Document", "proposed")
        assert i.key == f"FILE:{i.title}" and i.evidence[0].startswith("Agent-proposed (impact-analyst")
        assert any(e.startswith("Cited: ") for e in i.evidence)
    assert not set(setup.sc["not_impacted"]) & {i.title for i in reviewed["items"]}     # release notes left alone
    tools = [st.tool for st in agent_run.steps if st.kind == "tool_call"]
    assert tools[:2] == ["get_change", "list_impact"] and "search_repo" in tools and "read_file" in tools


def test_pipeline_merges_agent_items_without_touching_deterministic_ones(dataset, ground_truth):
    store = MemoryGraphStore()
    run = ingest_and_extract(dataset, OFFLINE, store, "T")
    ingest_repository(run, resolve_repo(dataset), OFFLINE, store, "T")
    analyse(run, OFFLINE)
    result = apply_change(run, store, dataset / ground_truth["change_scenarios"][0]["change_request"], OFFLINE)
    items = result.impact.items
    det = [i for i in items if i.origin == "deterministic"]
    agent = [i for i in items if i.origin == "agent"]
    assert len(agent) == 2 and len(det) == 17           # 18 expected minus the approval (none replayed here)
    assert [i.rank for i in items] == list(range(1, len(items) + 1))
    assert all(i.category == "possible" for i in agent)
    order = {"direct": 0, "indirect": 1, "possible": 2}
    assert [order[i.category] for i in items] == sorted(order[i.category] for i in items)
    assert run.agent_runs[-1].agent == "impact-analyst" and run.agent_runs[-1].output["subject"] == "CR-002"
    docs = result.package["documents_to_update"]
    assert {d["path"] for d in docs} == {i.title for i in agent} and all(d["origin"] == "agent" for d in docs)
    assert "## Documents to update" in result.markdown and "agent-proposed, citation verified" in result.markdown


def test_review_drops_what_it_cannot_verify(setup):
    agent = _agent(setup)
    cite = lambda p, n, q: {"path": p, "line_start": n, "quote": q}       # noqa: E731
    out = {"additional": [
        {"path": "docs/customer-faq.md", "reason": "wrong lines",
         "evidence": [cite("docs/customer-faq.md", 3, "You can upload PDF files only.")]},
        {"path": "docs/nope.md", "reason": "invented", "evidence": [cite("docs/nope.md", 1, "PDF up to 5 MB only")]},
        {"path": "src/kyc/config.py", "reason": "already covered",
         "evidence": [cite("src/kyc/config.py", 3, "MAX_UPLOAD_SIZE_BYTES = 5 * 1024 * 1024")]},
        {"path": ".copilot-tracking/research/2026-11-09/kyc-upload-validation-research.md", "reason": "history",
         "evidence": [cite(".copilot-tracking/research/2026-11-09/kyc-upload-validation-research.md", 1, "research")]},
        {"path": "docs/support-macros.md", "reason": "cites a different file",
         "evidence": [cite("docs/customer-faq.md", 11, "You can upload PDF files only.")]},
    ]}
    reviewed = agent.review(out)
    assert reviewed["items"] == []
    reasons = " | ".join(reviewed["dropped"])
    for expected in ("quote not found", "file not found", "already in the impact list", "historical HVE record",
                     "cites another file"):
        assert expected in reasons, reasons


def test_old_value_patterns_are_generic():
    import re

    diff = ChangeDiff(cr_id="C", requirement_id="R", from_version=1, to_version=2, category=None, changed_fields=[],
                      old_statement="", new_statement="", criteria_modified=[], criteria_added=[], criteria_removed=[],
                      criteria_unchanged=[], old_hash="", new_hash="", constraint_changes=[
                          ConstraintChange("max-size", "2 MB", "3 MB", [2 * 2**20], [3 * 2**20]),
                          ConstraintChange("file-types", "CSV", "CSV, XLSX", ["csv"], ["csv", "xlsx"])])
    pats = [re.compile(p, re.I) for p in old_value_patterns(diff)]
    hit = lambda text: any(p.search(text) for p in pats)                    # noqa: E731
    assert hit("Files up to 2 MB.") and hit("limit = 2097152") and hit("Only CSV exports are supported")
    assert hit("csv files only") and not hit("Files up to 3 MB.") and not hit("CSV and XLSX are supported")
    unchanged = ChangeDiff(**{**diff.__dict__, "constraint_changes": []})
    assert old_value_patterns(unchanged) == []


def test_without_constraint_changes_the_offline_agent_submits_nothing(setup):
    diff = ChangeDiff(**{**setup.diff.__dict__, "constraint_changes": []})
    agent = ImpactAnalyst(setup.store, diff, copy.deepcopy(setup.report), setup.run.repo, setup.run.documents)
    agent_run = agent.run("g", ScriptedBrain(agent.policy))
    assert agent_run.status == "completed" and agent_run.output["additional"] == []


class FakeClient:
    def __init__(self, turns):
        self.turns, self.requests = list(turns), []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.requests.append(json.loads(json.dumps(kw)))
        content, calls = self.turns.pop(0)
        tcs = [SimpleNamespace(id=f"c{i}-{len(self.requests)}", function=SimpleNamespace(name=n, arguments=json.dumps(a)))
               for i, (n, a) in enumerate(calls)]
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content, tool_calls=tcs or None))],
                               usage=SimpleNamespace(total_tokens=40))


def test_llm_brain_additions_go_through_review(setup):
    agent = _agent(setup)
    turns = [
        ("", [("get_change", {}), ("list_impact", {})]),
        ("Search for the old limit.", [("search_repo", {"pattern": r"5\s?MB", "scope": "all"})]),
        ("", [("submit", {"additional": [
            {"path": "docs/support-macros.md", "reason": "Support reply still asks for a PDF of at most 5 MB.",
             "evidence": [{"path": "docs/support-macros.md", "line_start": 8,
                           "quote": "of no more than 5 MB. Please save your document as a PDF and upload it again."}]},
            {"path": "docs/release-notes.md", "reason": "guess", "evidence": [
                {"path": "docs/release-notes.md", "line_start": 5, "quote": "PDF uploads are limited to 5 MB"}]}],
            "notes": "found one"})]),
    ]
    client = FakeClient(turns)
    agent_run = agent.run("find more", LLMBrain(client, "m", "groq"))
    assert agent_run.status == "completed" and agent_run.llm_calls == 3
    names = [t["function"]["name"] for t in client.requests[0]["tools"]]
    assert set(names) == {"get_change", "list_impact", "search_repo", "read_file", "graph_neighbors", "submit"}
    reviewed = agent.review(agent_run.output, agent_run.id)
    assert [i.title for i in reviewed["items"]] == ["docs/support-macros.md"]
    assert reviewed["dropped"] == ["docs/release-notes.md: citation not verified (quote not found at the cited lines)"]


def test_request_too_large_elides_old_tool_results_and_continues(setup):
    import httpx
    import openai

    agent = _agent(setup)
    state = {"n": 0}

    class Client(FakeClient):
        def _create(self, **kw):
            state["n"] += 1
            if state["n"] == 3:          # third request: provider says the conversation is too large
                raise openai.APIStatusError("Request too large (ITPM)", body=None,
                                            response=httpx.Response(413, request=httpx.Request("POST", "http://x")))
            if state["n"] == 4:
                tool_msgs = [m for m in kw["messages"] if m["role"] == "tool"]
                assert tool_msgs[0]["content"].startswith('{"elided"')       # oldest result removed
                assert not tool_msgs[-1]["content"].startswith('{"elided"')  # latest kept
            return super()._create(**kw)

    turns = [("", [("get_change", {}), ("list_impact", {})]),
             ("", [("search_repo", {"pattern": "5 MB", "scope": "all"}), ("search_repo", {"pattern": "only", "scope": "all"})]),
             ("", [("submit", {"additional": [], "notes": "nothing"})])]
    agent_run = agent.run("g", LLMBrain(Client(turns), "m", "groq"))
    assert agent_run.status == "completed"
    assert any("too large" in (s.content or "") for s in agent_run.steps if s.kind == "error")
