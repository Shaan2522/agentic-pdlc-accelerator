"""Units, consistency (contradiction) checks, coverage and quality - spec Features 4, 10, 11."""

import pytest

from hve_assurance.ai.offline import OfflineProvider
from hve_assurance.assurance.contradictions import Constraint, check_consistency, extract_constraints
from hve_assurance.assurance.coverage import coverage_report
from hve_assurance.assurance.quality import assess, rule_issues
from hve_assurance.assurance.units import eval_size_expr, normalize_type, parse_size_text, types_in_text
from hve_assurance.graph.memory_store import MemoryGraphStore
from hve_assurance.models import AcceptanceCriterion, RequirementVersion
from hve_assurance.pipeline import ingest_and_extract, ingest_repository


@pytest.fixture(scope="module")
def run(dataset):
    store, p = MemoryGraphStore(), OfflineProvider()
    r = ingest_and_extract(dataset, p, store, "T")
    ingest_repository(r, dataset / "repo", p, store, "T")
    return r, store


# ---------------------------------------------------------------- units


@pytest.mark.parametrize("text,binary,decimal", [("5 MB", 5242880, 5_000_000), ("5MB", 5242880, 5_000_000),
                                                 ("10 mb", 10485760, 10_000_000), ("2 MiB", 2097152, 2097152),
                                                 ("512 KB", 524288, 512_000)])
def test_size_text(text, binary, decimal):
    (sv,) = parse_size_text(text)
    assert (sv.binary, sv.decimal) == (binary, decimal)


def test_size_expressions_are_evaluated_safely():
    assert eval_size_expr("5 * 1024 * 1024") == 5242880
    assert eval_size_expr("5_000_000") == 5_000_000
    assert eval_size_expr("10 * MB") is None              # names are never resolved
    assert eval_size_expr("__import__('os')") is None
    assert eval_size_expr("2 ** 100000") is None           # no runaway exponent


def test_file_type_normalization():
    assert normalize_type(".PDF") == normalize_type("pdf") == normalize_type("application/pdf") == "pdf"
    assert normalize_type("image/jpeg") == normalize_type("JPEG") == "jpg"
    assert types_in_text("PDF, JPG and PNG documents") == {"pdf", "jpg", "png"}
    assert types_in_text("The customer shall upload documents") == frozenset()


# ---------------------------------------------------------------- consistency


def _gt_pairs(ground_truth):
    return {(inc["requirement"], inc["artifact"]) for inc in ground_truth["inconsistencies"]}


def test_seeded_inconsistencies_found_without_false_positives(run, dataset, ground_truth):
    r, _ = run
    findings = check_consistency(r.extraction.requirements, extract_constraints(dataset / "repo", r.scan),
                                 r.linking.links)
    contradictions = {(f.artifact_ids[0], f.artifact_ids[1]) for f in findings if f.kind == "contradiction"}
    assert contradictions == _gt_pairs(ground_truth)
    ambiguities = {f.artifact_ids[1] for f in findings if f.kind == "unit-ambiguity"}
    assert ambiguities == {u["artifact"] for u in ground_truth["unit_ambiguities"]}
    assert all(f.severity.value == "high" for f in findings if f.kind == "contradiction")
    assert not any("src/kyc/config.py" in f.artifact_ids for f in findings)     # config agrees with REQ-014


def _req(rid, statement):
    rv = RequirementVersion(id=rid, statement=statement)
    rv.content_hash = "x"
    return rv


def test_size_and_type_verdicts():
    req = _req("R-1", "Users may upload PDF files up to 5 MB.")
    cons = [Constraint("max-size", "a.py", "MAX_SIZE", "5*1024*1024", size=5 * 1024 * 1024),
            Constraint("max-size", "b.js", "MAX", "5000000", size=5_000_000),
            Constraint("max-size", "c.yaml", "x-max-size", "10485760", size=10485760),
            Constraint("file-types", "d.py", "TYPES", "pdf", types=frozenset({"pdf"})),
            Constraint("file-types", "e.js", "ACCEPT", ".png", types=frozenset({"png"}))]
    f = {x.artifact_ids[1]: x.kind for x in check_consistency([req], cons)}
    assert f == {"b.js": "unit-ambiguity", "c.yaml": "contradiction", "e.js": "contradiction"}


def test_with_several_requirements_only_linked_artifacts_are_compared():
    a, b = _req("R-1", "Avatars must be at most 1 MB."), _req("R-2", "Reports must be at most 20 MB.")
    cons = [Constraint("max-size", "avatar.py", "MAX_SIZE", "1 MB", size=2**20)]
    assert check_consistency([a, b], cons) == []           # nothing linked: no guess about which applies


# ---------------------------------------------------------------- criterion kinds, coverage, quality


def test_offline_criterion_kinds_match_ground_truth(run, ground_truth):
    r, _ = run
    got = {ac.id: ac.kind for rv in r.extraction.requirements for ac in rv.acceptance_criteria}
    for req in ground_truth["requirements"]:
        for ac in req["acceptance_criteria"]:
            assert got[ac["id"]] == ac["kind"], ac["id"]


def test_coverage_metrics_and_gaps(run, ground_truth):
    _, store = run
    rep = coverage_report(store)
    assert rep.orphan_tests == ground_truth["orphan_tests"]
    assert rep.criteria_total == 16 and rep.criteria_with_tests == 11 and rep.criteria_passing == 10
    by_id = {x.requirement_id: x for x in rep.requirements}
    assert by_id["REQ-014"].gaps == []                                        # positive, negative, boundary
    assert "No positive acceptance criterion" in by_id["REQ-011"].gaps        # only a negative criterion
    assert any("no linked test" in g for g in by_id["REQ-018"].gaps)
    assert "boundary" in {k for k, v in by_id["REQ-014"].kinds.items() if v.tested}


def test_quality_rules_flag_ground_truth_issues(run, ground_truth):
    r, _ = run
    results = {q.requirement_id: q for q in assess(r.extraction.requirements, OfflineProvider())}
    for qi in ground_truth["quality_issues"]:
        if qi.get("optional"):
            continue
        rules = {i.rule for i in results[qi["requirement"]].issues}
        expected = {"untestable" if x == "no-acceptance-criteria" else x for x in qi["issues"]}
        assert expected <= rules
    assert results["REQ-017"].score < 60 and results["REQ-014"].score == 100
    assert all(i.source == "rule" for q in results.values() for i in q.issues)   # offline: no AI issues
    assert results["REQ-017"].questions


def test_quality_rules_unit():
    rv = RequirementVersion(id="R", statement="The page should load quickly and must be user-friendly.",
                            req_type="non-functional",
                            acceptance_criteria=[AcceptanceCriterion(id="A", requirement_id="R", text="x")])
    rules = {i.rule for i in rule_issues(rv)}
    assert {"vague-term", "missing-threshold", "multiple-behaviours"} <= rules
    measured = RequirementVersion(id="R2", statement="Pages must load within 2 seconds.", req_type="non-functional",
                                  acceptance_criteria=[AcceptanceCriterion(id="B", requirement_id="R2", text="y")])
    assert rule_issues(measured) == []
