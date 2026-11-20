"""Trace investigator agent: assesses proposed links, drafts tests for untested criteria, reviews orphan tests.

Everything it submits is checked deterministically (cited lines, existing links / criteria / tests, draft-test
checks) and stays a proposal: link status and repository contents are never changed by the agent.
"""

import json
from types import SimpleNamespace

import pytest

from hve_assurance.agents.runtime import LLMBrain, ScriptedBrain
from hve_assurance.agents.trace_investigator import LinkView, TraceInvestigator
from hve_assurance.ai.offline import OfflineProvider
from hve_assurance.graph.memory_store import MemoryGraphStore
from hve_assurance.pipeline import analyse, ingest_and_extract, ingest_repository, investigate_traces, resolve_repo

OFFLINE = OfflineProvider()


@pytest.fixture(scope="module")
def run(dataset):
    store = MemoryGraphStore()
    r = ingest_and_extract(dataset, OFFLINE, store, "T")
    ingest_repository(r, resolve_repo(dataset), OFFLINE, store, "T")
    analyse(r, OFFLINE)
    return r


def _views(run, override: dict | None = None):
    out = []
    for ln in run.linking.links:
        status = (override or {}).get((ln.source_id, ln.target_id), ln.status.value)
        out.append(LinkView(ln.source_id, ln.target_id, ln.rel_type, status, ln.confidence, ln.evidence))
    return out


def _agent(run, links=None):
    return TraceInvestigator(run.repo, run.documents, run.extraction.requirements, run.scan, run.executions,
                             run.hve.steps, links if links is not None else _views(run))


def _by_kind(proposals, kind):
    return [p for p in proposals if p["kind"] == kind]


# ----------------------------------------------------------------------------- offline policy vs ground truth


def test_offline_investigation_matches_ground_truth(run, ground_truth):
    before = [(ln.source_id, ln.target_id, ln.rel_type, ln.status) for ln in run.linking.links]
    agent_run = investigate_traces(run, OFFLINE)
    assert agent_run.status == "completed" and agent_run.brain == "offline-policy"
    out = agent_run.output
    assert out["dropped"] == [] and out["summary"] == {"link-assessment": 6, "test-stub": 2, "orphan-test": 1,
                                                       "dropped": 0}
    # agents never change links
    assert [(ln.source_id, ln.target_id, ln.rel_type, ln.status) for ln in run.linking.links] == before

    truth = {tid.split("::")[-1]: set(t["criteria"]) for tid, t in ground_truth["tests"].items()}
    for p in _by_kind(out["proposals"], "link-assessment"):
        assert p["verified"], p                     # every cited passage found at the cited lines
        if p["link"]["relation"] == "test verifies criterion":
            test = p["link"]["src_key"].split("::")[-1]
            criterion = p["link"]["dst_key"].split("@")[0]
            expected = "supports" if criterion in truth[test] else "contradicts"
            assert p["verdict"] == expected, p
        else:                                       # REQ-X-7fc83c5d is addressed by HVE-TASK-008 P01-T03
            assert p["verdict"] == "supports" and p["evidence"][0]["path"].endswith("access-audit-plan.md")

    stubs = _by_kind(out["proposals"], "test-stub")
    assert sorted(p["criterion_id"] for p in stubs) == sorted(ground_truth["missing_tests"])
    for p in stubs:
        assert p["verified"] and all(c["ok"] for c in p["checks"])
        assert f"Verifies: {p['criterion_id']}" in p["code"] and "pytest.mark.skip" in p["code"]
        assert p["implementation_found"] is False             # no notification code exists in the sample repo
        compile(p["code"], p["file"], "exec")

    orphans = _by_kind(out["proposals"], "orphan-test")
    assert [p["subject_key"] for p in orphans] == ground_truth["orphan_tests"]
    assert orphans[0]["criterion_id"] is None and orphans[0]["verdict"] == "no-matching-criterion"


def test_human_decisions_close_items(run):
    """A link a human already confirmed or rejected is not an open item."""
    open_before = _agent(run).list_open_items(None)["proposed_links"]
    first = next(ln for ln in run.linking.links if ln.status.value == "proposed" and ln.rel_type == "VERIFIES")
    agent = _agent(run, _views(run, {(first.source_id, first.target_id): "confirmed"}))
    open_after = agent.list_open_items(None)["proposed_links"]
    assert len(open_after) == len(open_before) - 1
    assert all(i.get("test_id") != first.source_id.removeprefix("TEST:") for i in open_after)


# ----------------------------------------------------------------------------- deterministic review of submissions


def test_review_rejects_what_it_cannot_verify(run):
    agent = _agent(run)
    items = agent.list_open_items(None)
    ref = items["proposed_links"][0]["ref"]
    test_id = items["orphan_tests"][0]
    out = {
        "link_assessments": [
            {"link_ref": ref, "verdict": "supports", "rationale": "made-up quote",
             "evidence": [{"path": "tests/test_api.py", "line_start": 3, "quote": "assert everything_is_fine()"}]},
            {"link_ref": "L999", "verdict": "supports", "rationale": "no such link", "evidence": [{"path": "nowhere.py", "line_start": 1, "quote": "not a real passage"}]},
        ],
        "test_stubs": [
            {"criterion_id": "AC-018-01", "file": "tests/test_notify.py", "rationale": "invented API",
             "code": 'from kyc.notifications import send_email\n\ndef test_x():\n    """Verifies: AC-018-01."""\n'
                     '    assert send_email\n'},
            {"criterion_id": "AC-018-02", "file": "tests/test_notify.py", "rationale": "broken",
             "code": "def test_y(:\n    pass\n"},
            {"criterion_id": "AC-014-01", "file": "../outside.py", "rationale": "already tested",
             "code": "def test_z():\n    assert True\n"},
        ],
        "orphan_tests": [{"test_id": test_id, "criterion_id": "AC-404-01", "rationale": "unknown criterion", "evidence": [{"path": "nowhere.py", "line_start": 1, "quote": "not a real passage"}]},
                         {"test_id": "tests/nope.py::test_nope", "rationale": "unknown test", "evidence": [{"path": "nowhere.py", "line_start": 1, "quote": "not a real passage"}]}],
    }
    reviewed = agent.review(out)
    props = reviewed["proposals"]
    assert len(reviewed["dropped"]) == 3                       # unknown link ref, unknown criterion, unknown test
    link = _by_kind(props, "link-assessment")[0]
    assert link["verified"] is False and link["evidence"][0]["reason"] == "quote not found at the cited lines"

    stubs = {p["criterion_id"]: {c["check"]: c["ok"] for c in p["checks"]} for p in _by_kind(props, "test-stub")}
    invented = stubs["AC-018-01"]
    assert invented["parses as Python"] and invented["declares AC-018-01"]
    assert not invented["imports resolve (stdlib, pytest or repository modules)"]      # kyc.notifications does not exist
    assert stubs["AC-018-02"]["parses as Python"] is False
    tested = stubs["AC-014-01"]
    assert not tested["targets an untested source criterion"] and not tested["test file path"]
    assert not tested["declares AC-014-01"]
    assert all(p["verified"] is False for p in _by_kind(props, "test-stub"))


def test_tools_are_read_only_and_confined(run):
    agent = _agent(run)
    assert "error" in agent.read_file(SimpleNamespace(path="../../pyproject.toml", start=1, end=None))
    assert "error" in agent.read_file(SimpleNamespace(path="C:/Windows/win.ini", start=1, end=None))
    doc = agent.read_file(SimpleNamespace(path=run.documents[0].path, start=1, end=5))
    assert doc["line_end"] == 5
    hits = agent.search_repo(SimpleNamespace(pattern="sanitize_filename(", scope="code"))  # invalid regex -> literal
    assert hits["hits"] and all(not h["path"].startswith("tests/") for h in hits["hits"])
    names = {t.name for t in agent.tools()}
    assert not names & {"write_file", "confirm_link", "reject_link", "run_tests"}


# ----------------------------------------------------------------------------- LLM brain (fake tool-calling client)


class RespondingClient:
    """Fake tool-calling chat client: ``respond(messages, tools)`` returns (content, [(tool, args)]) or raises."""

    def __init__(self, respond):
        self.respond, self.requests = respond, []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.requests.append(json.loads(json.dumps(kw)))
        content, calls = self.respond(kw["messages"], [t["function"]["name"] for t in kw["tools"]])
        tcs = [SimpleNamespace(id=f"c{i}-{len(self.requests)}", function=SimpleNamespace(name=n, arguments=json.dumps(a)))
               for i, (n, a) in enumerate(calls)]
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content, tool_calls=tcs or None))],
                               usage=SimpleNamespace(total_tokens=50))


def _item(messages) -> object:
    brief = messages[1]["content"]
    return json.loads(brief.split("Item: ", 1)[1].split("\n\nEvidence already fetched:", 1)[0])


def test_llm_investigates_each_item_in_its_own_conversation(run):
    agent = _agent(run)
    items = agent.list_open_items(None)
    oversized = next(i for i in items["proposed_links"] if i.get("test_id", "").endswith("oversized_pdf_rejected"))
    test = agent.read_test(SimpleNamespace(test_id=oversized["test_id"]))
    stub = ('import pytest\n\n\n@pytest.mark.skip(reason="no implementation")\ndef test_email_queued():\n'
            '    """Verifies: {cid}. Draft."""\n    pytest.fail("draft")\n')

    def respond(messages, tools):
        item = _item(messages)
        tool_turns = sum(1 for m in messages if m["role"] == "tool")
        if isinstance(item, dict) and item.get("ref") == oversized["ref"]:
            line = test["assertions"][0]
            return "", [("submit", {"link_assessments": [
                {"link_ref": item["ref"], "verdict": "supports", "rationale": "Asserts rejection one byte over the limit.",
                 "evidence": [{"path": test["file"], "line_start": line["line"], "quote": line["text"]}]},
                {"link_ref": "L1", "verdict": "contradicts", "rationale": "smuggled: not this item", "evidence": [{"path": "nowhere.py", "line_start": 1, "quote": "not a real passage"}]}]})]
        if isinstance(item, dict) and "ref" in item:
            raise RuntimeError("model unavailable")                  # this item fails, the others continue
        if isinstance(item, dict):                                   # untested criterion: check, then submit
            assert "check_test_stub" in tools and "read_test" not in tools
            code = stub.format(cid=item["criterion_id"])
            if tool_turns == 0:
                return "Checking the draft.", [("check_test_stub", {"criterion_id": item["criterion_id"], "code": code,
                                                                    "file": "tests/test_notify_draft.py"})]
            return "", [("submit", {"test_stubs": [{"criterion_id": item["criterion_id"], "file": "tests/test_notify_draft.py",
                                                     "code": code, "rationale": "No notification code exists."}]})]
        assert "check_test_stub" not in tools                        # orphan test
        return "", [("submit", {"orphan_tests": [{"test_id": item, "criterion_id": None,
                                                  "rationale": "Covers filename sanitising, which no criterion states.",
                                                  "evidence": [{"path": item.split("::")[0], "line_start": 38,
                                                                "quote": "assert sanitize_filename("}]}]})]

    client = RespondingClient(respond)
    agent_run = agent.run("investigate", LLMBrain(client, "m", "groq"))
    n_links = len(items["proposed_links"])
    assert agent_run.status == "completed"
    assert all(len(r["messages"]) in (2, 4) for r in client.requests)   # fresh, short conversations
    assert len(agent_run.output["not_investigated"]) == n_links - 1
    reviewed = agent.review(agent_run.output)
    links = _by_kind(reviewed["proposals"], "link-assessment")
    assert [p["link"]["dst_key"].split("@")[0] for p in links] == ["AC-014-02"]    # the smuggled L1 was discarded
    assert links[0]["verified"]
    assert len(_by_kind(reviewed["proposals"], "test-stub")) == 2
    assert all(p["verified"] for p in _by_kind(reviewed["proposals"], "test-stub"))
    assert _by_kind(reviewed["proposals"], "orphan-test")[0]["criterion_id"] is None
    assert any(s.kind == "note" and s.content.startswith("Item 1/") for s in agent_run.steps)


def test_llm_quota_exhaustion_stops_the_investigation(run):
    import httpx
    import openai

    def respond(messages, tools):
        raise openai.RateLimitError("Rate limit reached: tokens per day", body=None,
                                    response=httpx.Response(429, request=httpx.Request("POST", "http://x")))

    agent = _agent(run)
    client = RespondingClient(respond)
    from hve_assurance.agents import runtime
    sleep, runtime.time.sleep = runtime.time.sleep, lambda s: None
    try:
        agent_run = agent.run("investigate", LLMBrain(client, "m", "groq"))
    finally:
        runtime.time.sleep = sleep
    assert agent_run.status == "failed" and len(client.requests) == 3          # one item, 3 attempts, then stop
    assert any("quota exhausted" in (s.content or "") for s in agent_run.steps)


def test_scripted_brain_is_deterministic(run):
    a1 = _agent(run)
    a2 = _agent(run)
    r1 = a1.run("g", ScriptedBrain(a1.policy))
    r2 = a2.run("g", ScriptedBrain(a2.policy))
    assert r1.output == r2.output


def test_unparseable_tool_arguments_are_returned_to_the_model(run):
    """Groq answers malformed tool-call JSON with HTTP 400; the model gets the error and retries."""
    import httpx
    import openai

    agent = _agent(run)
    orphan = agent.list_open_items(None)["orphan_tests"][0]
    agent.orphans = [orphan]
    agent.open_links, agent.untested = {}, []
    calls = {"n": 0}

    def respond(messages, tools):
        calls["n"] += 1
        if calls["n"] == 1:
            raise openai.BadRequestError("Failed to parse tool call arguments as JSON", body=None,
                                         response=httpx.Response(400, request=httpx.Request("POST", "http://x")))
        assert "rejected by the API" in messages[-1]["content"]
        return "", [("submit", {"orphan_tests": [{"test_id": orphan, "criterion_id": None, "rationale": "No criterion.",
                                                  "evidence": [{"path": orphan.split("::")[0], "line_start": 38,
                                                                "quote": "assert sanitize_filename("}]}]})]

    agent_run = agent.run("investigate", LLMBrain(RespondingClient(respond), "m", "groq"))
    assert agent_run.status == "completed" and agent_run.output["not_investigated"] == []
    assert any(s.kind == "error" and "rejected a tool call" in (s.content or "") for s in agent_run.steps)
    assert agent.review(agent_run.output)["proposals"][0]["verified"]
