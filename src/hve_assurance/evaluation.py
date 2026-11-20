"""Evaluation against the hand-authored ground truth. Metric definitions: docs/metrics.md (fixed beforehand)."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

from hve_assurance.ai.llm import LLMProvider, get_provider
from hve_assurance.assurance.approvals import approval_state
from hve_assurance.graph import mapping as m
from hve_assurance.graph.memory_store import MemoryGraphStore
from hve_assurance.models import ApprovalStatus, RequirementVersion
from hve_assurance.pipeline import analyse, apply_change, ingest_and_extract, ingest_repository, record_approval, resolve_repo

TARGETS = {"provenance_coverage": 0.95, "missing_test_recall": 0.90, "impact_recall": 0.80, "impact_precision": 0.75,
           "stale_approval_recall": 1.0, "package_completeness": 1.0}
PACKAGE_FIELDS = ["change_request_id", "requirement_id", "old_requirement", "new_requirement", "reason",
                  "affected_criteria", "candidate_components", "candidate_files", "tests_to_review", "open_questions",
                  "required_validations", "definition_of_done"]


@dataclass
class PR:
    tp: int
    fp: int
    fn: int

    @property
    def precision(self) -> float:
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else 1.0

    @property
    def recall(self) -> float:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else 1.0

    def as_dict(self) -> dict:
        return {"tp": self.tp, "fp": self.fp, "fn": self.fn, "precision": round(self.precision, 4),
                "recall": round(self.recall, 4)}


def _pr(predicted: set, truth: set) -> PR:
    return PR(len(predicted & truth), len(predicted - truth), len(truth - predicted))


def _match_requirements(extracted: list[RequirementVersion], gt_reqs: list[dict]) -> dict[str, str]:
    """GT key -> extracted requirement ID (explicit ID, else overlapping line span)."""
    out, used = {}, set()
    for g in gt_reqs:
        key = g["id"] or g["expected_id"]
        hit = next((r for r in extracted if g["id"] and r.id == g["id"]), None)
        if hit is None and not g["id"]:
            hit = next((r for r in extracted if r.id not in used and r.source_pointer and r.source_pointer.line_start
                        and r.source_pointer.line_start <= g["line_end"] and r.source_pointer.line_end >= g["line_start"]), None)
        if hit is not None:
            out[key] = hit.id
            used.add(hit.id)
    return out


def evaluate(dataset: Path, provider: LLMProvider | str = "offline", repo: Path | None = None) -> dict:
    provider = get_provider(provider) if isinstance(provider, str) else provider
    gt = json.loads((dataset / "ground_truth.json").read_text(encoding="utf-8"))
    store = MemoryGraphStore()
    t0 = time.perf_counter()
    run = ingest_and_extract(dataset, provider, store, "EVAL")
    ingest_repository(run, resolve_repo(dataset, repo), provider, store, "EVAL")
    analyse(run, provider)
    t_rtm = time.perf_counter() - t0
    baseline = list(run.extraction.requirements)
    m_ = {}

    # 1-4 extraction ------------------------------------------------------------------------
    matched = _match_requirements(baseline, gt["requirements"])
    m_["requirement_extraction"] = PR(len(matched), len(baseline) - len(matched),
                                      len(gt["requirements"]) - len(matched)).as_dict()
    covered = sum(1 for r in baseline if (r.source_pointer and r.source_pointer.line_start) or r.classification == "ai-proposed")
    m_["provenance_coverage"] = round(covered / len(baseline), 4) if baseline else 0.0
    by_id = {r.id: r for r in baseline}
    gt_acs = {(g["id"] or g["expected_id"], ac["id"]) for g in gt["requirements"] for ac in g["acceptance_criteria"]}
    got_acs = {(gk, ac.id) for gk, rid in matched.items() for ac in by_id[rid].acceptance_criteria if ac.origin == "source"}
    m_["source_criteria"] = _pr(got_acs, gt_acs).as_dict()

    # 5-8 traceability ----------------------------------------------------------------------
    active = ["proposed", "confirmed", "verified", "stale"]
    pred_links = {(e["src"].removeprefix("TEST:"), e["dst"].split("@")[0]) for e in store.edges(m.VERIFIES)
                  if e.get("status") in active}
    gt_links = {(t, ac) for t, v in gt["tests"].items() for ac in v["criteria"]}
    m_["test_criterion_links"] = _pr(pred_links, gt_links).as_dict()
    source_acs = [(rv, ac) for rv in baseline for ac in rv.acceptance_criteria if ac.origin == "source"]
    pred_missing = {ac.id for rv, ac in source_acs
                    if not store.neighbors(m.ac_key(ac.id, rv.version), [m.VERIFIES], "in", active)}
    m_["missing_test_detection"] = _pr(pred_missing, set(gt["missing_tests"])).as_dict()
    failing = {e.test_id for e in run.executions if e.outcome in ("failed", "error")}
    m_["failing_test_detection"] = _pr(failing, set(gt["failing_tests"])).as_dict()
    orphans = {f.artifact_ids[0] for f in run.findings if f.kind == "orphan-test"}
    m_["orphan_test_detection"] = _pr(orphans, set(gt["orphan_tests"])).as_dict()
    contr = {(f.artifact_ids[0], f.artifact_ids[1]) for f in run.findings if f.kind == "contradiction"}
    m_["contradiction_detection"] = _pr(contr, {(i["requirement"], i["artifact"]) for i in gt["inconsistencies"]}).as_dict()

    # 14 quality ----------------------------------------------------------------------------
    q = {r.requirement_id: {i.rule for i in r.issues} for r in run.quality}
    needed = [(qi["requirement"], "untestable" if x == "no-acceptance-criteria" else x)
              for qi in gt["quality_issues"] if not qi.get("optional") for x in qi["issues"]]
    m_["quality_rule_recall"] = round(sum(1 for rid, rule in needed if rule in q.get(rid, set())) / len(needed), 4)

    # replay scripted human approvals, then the change scenario --------------------------------
    decisions = json.loads((dataset / "decisions.json").read_text(encoding="utf-8"))
    for n, a in enumerate(decisions.get("approvals", []), 1):
        rv = by_id.get(a["requirement_id"])
        if rv is not None and rv.version == a["version"]:
            record_approval(store, rv, a["approver"], a["role"], a["decision"], f"eval-{n}")
    sc = gt["change_scenarios"][0]
    t1 = time.perf_counter()
    change = apply_change(run, store, dataset / sc["change_request"], provider)
    t_impact = time.perf_counter() - t1

    # 9-11 impact ---------------------------------------------------------------------------
    items = change.impact.items
    def hits(e): return [i for i in items if i.label == e["label"] and (i.title == e["match"] or i.title.startswith(e["match"]))]
    found = [e for e in sc["expected_impact"] if hits(e)]
    matched_keys = {i.key for e in sc["expected_impact"] for i in hits(e)}
    m_["impact"] = {
        "expected": len(sc["expected_impact"]), "predicted": len(items),
        "recall": round(len(found) / len(sc["expected_impact"]), 4),
        "precision": round(len(matched_keys) / len(items), 4) if items else 0.0,
        "category_accuracy": round(sum(1 for e in found if any(i.category == e["category"] for i in hits(e))) / len(found), 4)
        if found else 0.0,
        "missed": [e["match"] for e in sc["expected_impact"] if e not in found],
        "unexpected": [i.title for i in items if i.key not in matched_keys],
        "not_impacted_violations": [t for t in sc["not_impacted"] if any(i.title == t for i in items)]}
    # contribution of the impact-analyst agent: the same scoring on the deterministic items alone
    det = [i for i in items if i.origin == "deterministic"]
    agent_items = [i for i in items if i.origin == "agent"]
    det_found = [e for e in sc["expected_impact"] if any(i in det for i in hits(e))]
    m_["impact"]["without_agents"] = {"recall": round(len(det_found) / len(sc["expected_impact"]), 4),
                                      "predicted": len(det)}
    m_["impact"]["agent"] = {"proposed": len(agent_items),
                             "correct": sum(1 for i in agent_items if i.key in matched_keys),
                             "outside_graph_found": sum(1 for e in sc["expected_impact"]
                                                        if e.get("outside_graph") and e in found)}

    # 12 stale approvals ------------------------------------------------------------------------
    current_hash = {n["requirement_id"]: n.get("content_hash") for n in m.current_requirements(store)}
    states = [(a["artifact_id"], a["artifact_version"],
               approval_state(a["decision"], a["approved_hash"], current_hash.get(a["artifact_id"])))
              for a in store.nodes("Approval")]
    gt_stale = {(s["requirement"], s["version"]) for s in sc["stale_approvals"]}
    reported = {(rid, v) for rid, v, st in states if st == ApprovalStatus.STALE}
    m_["stale_approvals"] = {"recall": round(len(reported & gt_stale) / len(gt_stale), 4),
                             "false_stale": sorted(f"{r} v{v}" for r, v in reported - gt_stale)}

    # 13 package ------------------------------------------------------------------------------
    pkg = change.package
    complete = [f for f in PACKAGE_FIELDS if pkg.get(f)]
    criteria_ok = pkg.get("affected_criteria") == sc["criteria_modified"]
    m_["package_completeness"] = round((len(complete) + criteria_ok) / (len(PACKAGE_FIELDS) + 1), 4)

    # 15 time -----------------------------------------------------------------------------------
    m_["timing_seconds"] = {"rtm_and_analysis": round(t_rtm, 3), "change_impact_and_package": round(t_impact, 3),
                            "total": round(t_rtm + t_impact, 3), "manual_baseline": None,
                            "reduction": "not measured (requires a timed manual exercise; see docs/metrics.md)"}

    checks = {
        "provenance_coverage": m_["provenance_coverage"] >= TARGETS["provenance_coverage"],
        "missing_test_recall": m_["missing_test_detection"]["recall"] >= TARGETS["missing_test_recall"],
        "impact_recall": m_["impact"]["recall"] >= TARGETS["impact_recall"],
        "impact_precision": m_["impact"]["precision"] >= TARGETS["impact_precision"],
        "stale_approval_recall": m_["stale_approvals"]["recall"] >= 1.0 and not m_["stale_approvals"]["false_stale"],
        "package_completeness": m_["package_completeness"] >= 1.0,
    }
    return {"provider": provider.name, "model": getattr(provider, "model", None), "dataset": dataset.name,
            "llm_calls": getattr(provider, "calls", 0), "llm_cache_hits": getattr(provider, "cache_hits", 0),
            "llm_warnings": list(getattr(provider, "warnings", [])), "metrics": m_, "targets": TARGETS,
            "target_checks": checks, "all_targets_met": all(checks.values())}


def render_table(results: list[dict]) -> str:
    def row(label, fn):
        return f"| {label} | " + " | ".join(fn(r["metrics"]) for r in results) + " |"
    pct = lambda x: f"{x * 100:.1f}%"  # noqa: E731
    lines = ["| Metric | " + " | ".join(r["provider"] for r in results) + " |",
             "|---|" + "---|" * len(results),
             row("Requirement extraction P / R", lambda m: f"{pct(m['requirement_extraction']['precision'])} / {pct(m['requirement_extraction']['recall'])}"),
             row("**Provenance coverage** (≥95%)", lambda m: pct(m["provenance_coverage"])),
             row("Source-criterion recall", lambda m: pct(m["source_criteria"]["recall"])),
             row("Test→criterion links P / R", lambda m: f"{pct(m['test_criterion_links']['precision'])} / {pct(m['test_criterion_links']['recall'])}"),
             row("**Missing-test detection** R (≥90%) / P", lambda m: f"{pct(m['missing_test_detection']['recall'])} / {pct(m['missing_test_detection']['precision'])}"),
             row("Failing / orphan test detection R", lambda m: f"{pct(m['failing_test_detection']['recall'])} / {pct(m['orphan_test_detection']['recall'])}"),
             row("Contradiction detection P / R", lambda m: f"{pct(m['contradiction_detection']['precision'])} / {pct(m['contradiction_detection']['recall'])}"),
             row("**Impact recall** (≥80%)", lambda m: pct(m["impact"]["recall"])),
             row("**Impact precision** (≥75%)", lambda m: pct(m["impact"]["precision"])),
             row("Impact recall without agents / agent items correct", lambda m: (
                 f"{pct(m['impact']['without_agents']['recall'])} / "
                 f"{m['impact']['agent']['correct']} of {m['impact']['agent']['proposed']}")
                 if "without_agents" in m["impact"] else "n/a (older run)"),
             row("Impact category accuracy", lambda m: pct(m["impact"]["category_accuracy"])),
             row("**Stale-approval detection** (100%, 0 false)", lambda m: f"{pct(m['stale_approvals']['recall'])}, {len(m['stale_approvals']['false_stale'])} false"),
             row("Change-package completeness", lambda m: pct(m["package_completeness"])),
             row("Quality-rule recall", lambda m: pct(m["quality_rule_recall"])),
             row("Time: RTM + analysis / impact + package", lambda m: f"{m['timing_seconds']['rtm_and_analysis']:.2f}s / {m['timing_seconds']['change_impact_and_package']:.2f}s")]
    return "\n".join(lines)
