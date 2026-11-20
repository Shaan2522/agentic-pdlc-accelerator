"""Trace-link generation against ground truth, and the trust-model guarantees of Feature 8."""

import pytest

from hve_assurance.ai.offline import OfflineProvider
from hve_assurance.ai.schemas import CandidateLink
from hve_assurance.graph import mapping as m
from hve_assurance.graph.memory_store import MemoryGraphStore
from hve_assurance.models import LinkStatus
from hve_assurance.pipeline import ingest_and_extract, ingest_repository


def _run(dataset, provider=None):
    provider = provider or OfflineProvider()
    store = MemoryGraphStore()
    run = ingest_and_extract(dataset, provider, store, "KYC-POC")
    ingest_repository(run, dataset / "repo", provider, store, "KYC-POC")   # plain repo: no git
    return run, store


@pytest.fixture(scope="module")
def linked(dataset):
    return _run(dataset)


def _verifies(run):
    out = {}
    for link in run.linking.by_type(m.VERIFIES):
        test = link.source_id.removeprefix("TEST:")
        out.setdefault(test, []).append((link.target_id.split("@")[0], link))
    return out


def test_test_to_criterion_links_match_ground_truth(linked, ground_truth):
    run, _ = linked
    got = _verifies(run)
    for tid, gt in ground_truth["tests"].items():
        assert sorted(ac for ac, _ in got.get(tid, [])) == sorted(gt["criteria"]), tid


def test_exact_ids_verified_rules_only_proposed(linked, ground_truth):
    run, _ = linked
    got = _verifies(run)
    for tid, gt in ground_truth["tests"].items():
        for _, link in got.get(tid, []):
            if gt["declared"]:
                assert link.status == LinkStatus.VERIFIED and link.link_source == "exact-id"
            else:
                assert link.status == LinkStatus.PROPOSED and link.link_source == "rule"
                assert 0 < link.confidence <= 0.9


def test_task_requirement_links(linked, ground_truth):
    run, _ = linked
    got = {}
    for link in run.linking.by_type(m.ADDRESSED_BY):
        got.setdefault(link.target_id.removeprefix("TASK:"), {})[link.source_id.split("@")[0]] = link
    for tid, gt in ground_truth["hve_tasks"].items():
        assert sorted(got[tid]) == sorted(gt["requirements"])
        for rid in gt.get("requirements_without_id_in_plan", []):
            assert got[tid][rid].status == LinkStatus.PROPOSED


def test_review_findings_concern_requirements(linked, ground_truth):
    run, _ = linked
    concerns = {(link.source_id, link.target_id.split("@")[0]) for link in run.linking.by_type(m.CONCERNS)}
    for fid, gt in ground_truth["review_findings"].items():
        for rid in gt["requirements"]:
            assert (m.review_key(fid), rid) in concerns


def test_orphans_and_missing_tests(linked, ground_truth):
    run, store = linked
    orphans = [f.artifact_ids[0] for f in run.findings if f.kind == "orphan-test"]
    assert orphans == ground_truth["orphan_tests"]
    source_acs_without_tests = sorted(
        n["criterion_id"] for n in store.nodes("AcceptanceCriterion")
        if n["origin"] == "source" and not store.neighbors(n["key"], [m.VERIFIES], "in"))
    assert source_acs_without_tests == ground_truth["missing_tests"]


def test_without_git_file_links_are_at_most_confirmed(linked):
    run, _ = linked
    for link in run.linking.by_type(m.TOUCHES_FILE) + run.linking.by_type(m.MODIFIES):
        assert link.status in (LinkStatus.CONFIRMED, LinkStatus.PROPOSED)
    planned_only = [link for link in run.linking.by_type(m.MODIFIES) if link.target_id == "CODE:api/openapi.yaml"]
    assert planned_only and planned_only[0].status == LinkStatus.PROPOSED


def test_executions_link_and_failing_result_in_graph(linked, ground_truth):
    run, store = linked
    assert len(run.linking.by_type(m.EXECUTES)) == len(ground_truth["tests"])
    failing = ground_truth["failing_tests"][0]
    execs = [n for _, n in store.neighbors(m.test_key(failing), [m.EXECUTES], "in")]
    assert [e["outcome"] for e in execs] == ["failed"]


class HallucinatingProvider(OfflineProvider):
    name = "hallucinating"

    def recommend_links(self, sources, targets, purpose):
        return [CandidateLink(source_id=s.id, target_id="AC-999-99", score=0.99, rationale="made up")
                for s in sources] + [CandidateLink(source_id="tests/nope.py::test_x", target_id=targets[0].id,
                                                   score=0.99, rationale="made up")]


def test_provider_invented_ids_are_dropped(dataset):
    run, _ = _run(dataset, HallucinatingProvider())
    targets = {link.target_id for link in run.linking.by_type(m.VERIFIES)}
    sources = {link.source_id for link in run.linking.by_type(m.VERIFIES)}
    assert not any("AC-999-99" in t for t in targets)
    assert "TEST:tests/nope.py::test_x" not in sources
    assert all(link.status == LinkStatus.VERIFIED for link in run.linking.by_type(m.VERIFIES))


def test_planned_only_file_link_has_reduced_confidence(linked):
    run, _ = linked
    planned = next(link for link in run.linking.by_type(m.MODIFIES) if link.target_id == "CODE:api/openapi.yaml")
    assert planned.status == LinkStatus.PROPOSED and planned.confidence == 0.5
