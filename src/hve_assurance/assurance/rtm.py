"""Requirements Traceability Matrix (spec Feature 9).

One row per (current requirement version, acceptance criterion); a requirement without criteria
gets a single row. Status logic:

* GREEN  - approved requirement, verified implementation link, passing test evidence for every
           criterion, all links verified.
* AMBER  - proposed/confirmed-but-unverified links, missing review, unapproved items, tests not run.
* RED    - missing test, failing test, unresolved contradiction / high finding, stale evidence or
           stale approval.

Pass/fail comes only from TestExecution nodes (JUnit). Approval staleness comes only from the
content hash.
"""

from __future__ import annotations

import csv
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from hve_assurance.graph import mapping as m
from hve_assurance.graph.store import GraphStore
from hve_assurance.models import AssuranceStatus, Finding, LinkStatus

ACTIVE_LINK = [s.value for s in (LinkStatus.PROPOSED, LinkStatus.CONFIRMED, LinkStatus.VERIFIED, LinkStatus.STALE)]
_LINK_RANK = {"stale": 0, "proposed": 1, "confirmed": 2, "verified": 3}
_STATUS_RANK = {AssuranceStatus.GREEN: 0, AssuranceStatus.AMBER: 1, AssuranceStatus.RED: 2}
BLOCKING_SEVERITIES = {"high", "critical"}


def worst(*statuses: AssuranceStatus) -> AssuranceStatus:
    return max(statuses, key=_STATUS_RANK.__getitem__, default=AssuranceStatus.GREEN)


@dataclass
class _Reasons:
    red: list[str] = field(default_factory=list)
    amber: list[str] = field(default_factory=list)

    @property
    def status(self) -> AssuranceStatus:
        if self.red:
            return AssuranceStatus.RED
        if self.amber:
            return AssuranceStatus.AMBER
        return AssuranceStatus.GREEN

    def all(self) -> list[str]:
        return [f"RED: {r}" for r in self.red] + [f"AMBER: {a}" for a in self.amber]


@dataclass
class RTMRow:
    requirement_id: str
    version: int
    requirement: str
    source: str
    classification: str
    review_status: str
    criterion_id: str
    criterion: str
    criterion_origin: str
    hve_tasks: str
    code_evidence: str
    test_cases: str
    latest_result: str
    review_evidence: str
    link_status: str
    assurance_status: str
    reasons: str
    criterion_status: str = "-"       # the criterion's own evidence only (excludes requirement-level issues)
    criterion_reasons: str = ""


@dataclass
class RequirementSummary:
    requirement_id: str
    version: int
    statement: str
    assurance_status: AssuranceStatus
    reasons: list[str]
    criteria_total: int
    criteria_with_tests: int
    criteria_passing: int


def _weakest_link(statuses: Iterable[str]) -> str:
    vals = [s for s in statuses if s in _LINK_RANK]
    return min(vals, key=_LINK_RANK.__getitem__) if vals else "-"


def _join(items: Iterable[str]) -> str:
    seen = sorted(set(i for i in items if i))       # deterministic across graph backends
    return "; ".join(seen) if seen else "-"


def _latest_execution(store: GraphStore, test_key: str) -> dict | None:
    execs = [n for _, n in store.neighbors(test_key, [m.EXECUTES], "in")]
    if not execs:
        return None
    return max(execs, key=lambda n: (n.get("executed_at") or "", n["key"]))


def build_rtm(store: GraphStore, findings: Iterable[Finding] = ()) -> tuple[list[RTMRow], list[RequirementSummary]]:
    findings = list(findings)
    rows: list[RTMRow] = []
    summaries: list[RequirementSummary] = []
    approvals = store.nodes("Approval")

    for req in m.current_requirements(store):
        if req.get("review_status") == "rejected":
            continue
        rid, rkey = req["requirement_id"], req["key"]
        rr = _Reasons()
        link_statuses: list[str] = []

        # ---- requirement-level governance
        if req.get("review_status") != "approved":
            rr.amber.append("requirement not approved")
        if req.get("classification") == "ai-proposed":
            rr.amber.append("AI-proposed requirement without source passage")
        approved = [ap for ap in approvals if ap.get("artifact_id") == rid and ap.get("decision") == "approved"]
        # an older approval is stale only until a human approves the current content again
        if not any(ap.get("approved_hash") == req.get("content_hash") for ap in approved):
            for ap in approved:
                rr.red.append(f"stale approval by {ap.get('approver', '?')} (v{ap.get('artifact_version')})")

        # ---- implementation evidence
        tasks = store.neighbors(rkey, [m.ADDRESSED_BY], "out", ACTIVE_LINK)
        code: list[str] = []
        reviews: list[str] = []
        if not tasks:
            rr.amber.append("no implementation evidence (HVE task)")
        for edge, task in tasks:
            link_statuses.append(edge.get("status", ""))
            if edge.get("status") == "stale":
                rr.red.append(f"stale implementation link to {task['key']}")
            elif edge.get("status") != "verified":
                rr.amber.append(f"implementation link to {task['key']} not verified")
            code += [n.get("path", n["key"]) for _, n in store.neighbors(task["key"], [m.TOUCHES_FILE], "out")]
            if task.get("review_outcome"):
                reviews.append(f"{task['key']}: {task['review_outcome']}")
            else:
                rr.amber.append(f"missing review for {task['key']}")
        code += [n.get("path", n["key"]) for _, n in store.neighbors(rkey, [m.IMPLEMENTS], "in", ACTIVE_LINK)]

        for edge, rf in store.neighbors(rkey, [m.CONCERNS], "in", ACTIVE_LINK):
            reviews.append(f"{rf.get('finding_id', rf['key'])} [{rf.get('severity', '?')}]")
            if not rf.get("resolved") and rf.get("severity") in BLOCKING_SEVERITIES:
                rr.red.append(f"unresolved review finding {rf.get('finding_id', rf['key'])}")
        for f in findings:
            if (rid in f.artifact_ids or rkey in f.artifact_ids) and f.status not in {"resolved", "dismissed"} \
                    and f.kind == "contradiction":
                rr.red.append(f"unresolved contradiction {f.finding_id}")

        # ---- criteria / tests
        acs = sorted((n for _, n in store.neighbors(rkey, [m.HAS_CRITERION], "out")), key=lambda n: n["criterion_id"])
        if not acs:
            rr.red.append("no acceptance criteria, so no test evidence possible")
        with_tests = passing = 0
        ac_rows: list[tuple[dict | None, _Reasons, list[str], str]] = []
        for ac in acs:
            ar = _Reasons()
            if ac.get("origin") == "generated" and ac.get("review_status") != "approved":
                ar.amber.append("criterion is an unapproved AI proposal")
            tests = store.neighbors(ac["key"], [m.VERIFIES], "in", ACTIVE_LINK)
            names, results = [], []
            if not tests:
                ar.red.append("missing test")
            else:
                with_tests += 1
            for edge, t in tests:
                names.append(t.get("name", t["key"]))
                link_statuses.append(edge.get("status", ""))
                if edge.get("status") == "stale":
                    ar.red.append(f"stale test link {t.get('name')}")
                elif edge.get("status") == "proposed":
                    ar.amber.append(f"test link {t.get('name')} only proposed ({edge.get('link_source')})")
                elif edge.get("status") == "confirmed":
                    ar.amber.append(f"test link {t.get('name')} confirmed but not verified")
                ex = _latest_execution(store, t["key"])
                outcome = ex.get("outcome") if ex else "not run"
                results.append(outcome)
                if outcome in ("failed", "error"):
                    ar.red.append(f"failing test {t.get('name')}")
                elif outcome == "not run":
                    ar.amber.append(f"test {t.get('name')} not run")
                elif outcome == "skipped":
                    ar.amber.append(f"test {t.get('name')} skipped")
            if tests and all(r == "passed" for r in results):
                passing += 1
            if not results:
                latest = "no test"
            elif any(r in ("failed", "error") for r in results):
                latest = "failed"
            elif all(r == "passed" for r in results):
                latest = "passed"
            else:
                latest = "not run" if "not run" in results else "skipped"
            ac_rows.append((ac, ar, names, latest))
        if not acs:
            ac_rows.append((None, _Reasons(), [], "no test"))

        req_status = worst(rr.status, *(ar.status for _, ar, *_ in ac_rows))
        src = (f"{req.get('src_document')} §{req.get('src_section')} L{req.get('src_line_start')}-{req.get('src_line_end')}"
               if req.get("src_line_start") else "no source passage")
        for ac, ar, names, latest in ac_rows:
            row_status = worst(rr.status, ar.status)
            rows.append(RTMRow(
                requirement_id=rid, version=req["version"], requirement=req["statement"], source=src,
                classification=req.get("classification", ""), review_status=req.get("review_status", ""),
                criterion_id=ac["criterion_id"] if ac else "-", criterion=ac["text"] if ac else "-",
                criterion_origin=ac.get("origin", "") if ac else "-",
                hve_tasks=_join(t["key"] for _, t in tasks), code_evidence=_join(code), test_cases=_join(names),
                latest_result=latest, review_evidence=_join(reviews), link_status=_weakest_link(link_statuses),
                assurance_status=row_status.value, reasons=" | ".join(rr.all() + ar.all()),
                criterion_status=ar.status.value if ac else "-", criterion_reasons=" | ".join(ar.all())))
        summaries.append(RequirementSummary(
            requirement_id=rid, version=req["version"], statement=req["statement"], assurance_status=req_status,
            reasons=sorted(dict.fromkeys(rr.all() + [r for _, ar, *_ in ac_rows for r in ar.all()]),
                           key=lambda r: not r.startswith("RED")),
            criteria_total=len(acs), criteria_with_tests=with_tests, criteria_passing=passing))
    return rows, summaries


# ---------------------------------------------------------------------- writers

_ICON = {"green": "GREEN", "amber": "AMBER", "red": "RED"}


def write_csv(rows: list[RTMRow], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(RTMRow.__dataclass_fields__))
        w.writeheader()
        for r in rows:
            w.writerow(asdict(r))
    return path


def _md(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def write_markdown(rows: list[RTMRow], summaries: list[RequirementSummary], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    counts = {s: sum(1 for x in summaries if x.assurance_status.value == s) for s in ("green", "amber", "red")}
    out = ["# Requirements Traceability Matrix", "",
           f"Requirements: {len(summaries)} | Green: {counts['green']} | Amber: {counts['amber']} | Red: {counts['red']}",
           "", "## Requirement summary", "",
           "| Requirement | Status | Criteria | With tests | Passing | Reasons |", "|---|---|---|---|---|---|"]
    for s in summaries:
        out.append(f"| {s.requirement_id} v{s.version} | {_ICON[s.assurance_status.value]} | {s.criteria_total} | "
                   f"{s.criteria_with_tests} | {s.criteria_passing} | {_md('; '.join(s.reasons) or '-')} |")
    out += ["", "## Matrix", "",
            "| Requirement | Source | Criterion | HVE task | Code | Tests | Result | Review | Links | Status |",
            "|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        out.append(f"| {r.requirement_id} | {_md(r.source)} | {r.criterion_id}: {_md(r.criterion)} | {_md(r.hve_tasks)} | "
                   f"{_md(r.code_evidence)} | {_md(r.test_cases)} | {r.latest_result} | {_md(r.review_evidence)} | "
                   f"{r.link_status} | {_ICON[r.assurance_status]} |")
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return path
