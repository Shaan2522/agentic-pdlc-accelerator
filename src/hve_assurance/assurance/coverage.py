"""Requirement-to-test assurance (spec Feature 10).

Per current requirement: which test-case *kinds* (positive / negative / boundary) its acceptance
criteria cover, which of those are backed by linked tests, and which are passing (JUnit only).

Gaps (advisory):
* no positive case;
* no negative case for functional and security requirements;
* no boundary case when the statement contains a numeric threshold;
* a kind that has criteria but no linked test.

Metrics: acceptance-criterion coverage, passing-evidence coverage, orphan-test count.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from hve_assurance.assurance.units import has_threshold
from hve_assurance.graph import mapping as m
from hve_assurance.graph.store import GraphStore

ACTIVE = ["proposed", "confirmed", "verified", "stale"]
KINDS = ("positive", "negative", "boundary")
FAILURE_WORDS = re.compile(r"\b(reject\w*|den(y|ied)|fail\w*|error|invalid|never|not|without|unauthori[sz]ed|"
                           r"unauthenticated|infected|exceed\w*|larger|above)\b", re.I)
NEEDS_NEGATIVE = {"functional", "security"}


@dataclass
class KindCoverage:
    criteria: list[str] = field(default_factory=list)
    tested: list[str] = field(default_factory=list)
    passing: list[str] = field(default_factory=list)
    tests: list[str] = field(default_factory=list)


@dataclass
class RequirementCoverage:
    requirement_id: str
    version: int
    statement: str
    req_type: str
    has_threshold: bool
    criteria_total: int
    criteria_with_tests: int
    criteria_passing: int
    kinds: dict[str, KindCoverage]
    gaps: list[str]


@dataclass
class CoverageReport:
    requirements: list[RequirementCoverage]
    criteria_total: int
    criteria_with_tests: int
    criteria_passing: int
    tests_total: int
    orphan_tests: list[str]

    @property
    def criterion_coverage(self) -> float:
        return self.criteria_with_tests / self.criteria_total if self.criteria_total else 0.0

    @property
    def passing_coverage(self) -> float:
        return self.criteria_passing / self.criteria_total if self.criteria_total else 0.0

    def as_dict(self) -> dict:
        return {**asdict(self), "criterion_coverage": round(self.criterion_coverage, 4),
                "passing_coverage": round(self.passing_coverage, 4)}


def covered_kinds(kind: str, text: str) -> set[str]:
    """A boundary criterion that describes an accepted value also covers the positive case."""
    kinds = {kind} if kind in KINDS else set()
    if kind == "boundary":
        kinds.add("negative" if FAILURE_WORDS.search(text) else "positive")
    return kinds


def _latest_outcome(store: GraphStore, test_key: str) -> str:
    execs = [n for _, n in store.neighbors(test_key, [m.EXECUTES], "in")]
    if not execs:
        return "not run"
    return max(execs, key=lambda n: (n.get("executed_at") or "", n["key"]))["outcome"]


def coverage_report(store: GraphStore) -> CoverageReport:
    reqs: list[RequirementCoverage] = []
    totals = [0, 0, 0]
    for req in m.current_requirements(store):
        if req.get("review_status") == "rejected":
            continue
        kinds = {k: KindCoverage() for k in KINDS}
        n_total = n_tested = n_passing = 0
        for _, ac in store.neighbors(req["key"], [m.HAS_CRITERION], "out"):
            n_total += 1
            tests = store.neighbors(ac["key"], [m.VERIFIES], "in", ACTIVE)
            outcomes = [_latest_outcome(store, t["key"]) for _, t in tests]
            tested, passing = bool(tests), bool(tests) and all(o == "passed" for o in outcomes)
            n_tested += tested
            n_passing += passing
            for k in covered_kinds(ac.get("kind", "other"), ac.get("text", "")):
                kc = kinds[k]
                kc.criteria.append(ac["criterion_id"])
                if tested:
                    kc.tested.append(ac["criterion_id"])
                    kc.tests += [t["name"] for _, t in tests if t["name"] not in kc.tests]
                if passing:
                    kc.passing.append(ac["criterion_id"])
        threshold = has_threshold(req["statement"])
        gaps = []
        if not kinds["positive"].criteria:
            gaps.append("No positive acceptance criterion")
        if req.get("req_type") in NEEDS_NEGATIVE and not kinds["negative"].criteria:
            gaps.append("No negative / failure acceptance criterion")
        if threshold and not kinds["boundary"].criteria:
            gaps.append("Statement has a numeric limit but no boundary-value criterion")
        for k in KINDS:
            if kinds[k].criteria and not kinds[k].tested:
                gaps.append(f"{k.capitalize()} criteria have no linked test")
        totals[0] += n_total
        totals[1] += n_tested
        totals[2] += n_passing
        reqs.append(RequirementCoverage(
            requirement_id=req["requirement_id"], version=req["version"], statement=req["statement"],
            req_type=req.get("req_type", ""), has_threshold=threshold, criteria_total=n_total,
            criteria_with_tests=n_tested, criteria_passing=n_passing, kinds=kinds, gaps=gaps))

    tests = store.nodes("TestCase")
    orphans = sorted(t["test_id"] for t in tests if not store.neighbors(t["key"], [m.VERIFIES], "out", ACTIVE))
    return CoverageReport(reqs, totals[0], totals[1], totals[2], len(tests), orphans)
