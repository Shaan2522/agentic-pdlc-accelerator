"""Change-impact analysis (spec Feature 13; bounds from plan item #9).

Starting point: the superseded requirement version (its links carry the existing evidence).

* DIRECT   - one hop from the requirement or its criteria (criteria count as part of the requirement)
             over non-proposed edges: implementing HVE task, verifying tests, approvals, review
             findings, the source document.
* INDIRECT - two hops through task -> plan step / file (restricted to the plan steps that cite this
             requirement) or test -> imported code.
* POSSIBLE - reached only through PROPOSED links, or a deterministic rule hit with no graph edge:
             an artifact that declares the old limit / file types / duration, a test that hard-codes the
             old limit or names the old duration, or a file the same task touched for other requirements.
Traversal never exceeds two hops. Items rank by category, then confidence.

An LLM may add explanations to already-selected items; it can never add items here (precision). The separate
impact-analyst agent may add ``possible`` items outside the graph, each backed by a verified citation and
labelled ``origin="agent"``.
Every item stays ``proposed`` until a human confirms it or marks it not affected.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from hve_assurance.ai.schemas import LinkText
from hve_assurance.assurance.contradictions import Constraint
from hve_assurance.assurance.units import duration_text_patterns
from hve_assurance.assurance.versioning import ChangeDiff
from hve_assurance.graph import mapping as m
from hve_assurance.graph.store import GraphStore
from hve_assurance.models import LinkStatus, TraceLink

ORDER = {"direct": 0, "indirect": 1, "possible": 2}
ACTIVE = ["proposed", "confirmed", "verified", "stale"]
EVIDENCE_BACKED = {"verified", "confirmed", "stale"}


@dataclass
class ImpactItem:
    key: str
    label: str
    title: str
    category: str
    confidence: float
    evidence: list[str] = field(default_factory=list)
    paths: list[str] = field(default_factory=list)
    recommended_action: str = ""
    reviewer: str = ""
    explanation: str | None = None
    explanation_source: str | None = None
    rank: int = 0
    status: str = "proposed"          # proposed | confirmed | not-affected (human decision)
    origin: str = "deterministic"     # deterministic (graph + rules) | agent (impact-analyst, cited and verified)

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class ImpactReport:
    diff: ChangeDiff
    items: list[ImpactItem]
    carried_links: list[TraceLink]
    stale_approvals: list[str]
    summary: str

    def by_category(self) -> dict[str, list[ImpactItem]]:
        out: dict[str, list[ImpactItem]] = {"direct": [], "indirect": [], "possible": []}
        for i in self.items:
            out[i.category].append(i)
        return out


def _reviewer(label: str, title: str) -> str:
    if label == "CodeArtifact":
        if title.startswith(("api/",)) or title.endswith((".yaml", ".yml", ".json")):
            return "architect"
        if title.startswith(("frontend/", "web/", "ui/")) or title.endswith((".js", ".jsx", ".ts", ".tsx")):
            return "frontend engineer"
        return "engineer (HVE Core)"
    return {"TestCase": "qa-lead", "HVETask": "engineering lead (HVE Core)", "PlanStep": "engineering lead (HVE Core)",
            "Approval": "product-owner", "Source": "business-analyst", "ReviewFinding": "reviewer"}.get(label, "reviewer")


def _action(item: ImpactItem, diff: ChangeDiff) -> str:
    label, cr = item.label, diff.cr_id
    if label == "Source":
        return f"Update {item.title} to the {cr} wording, or record {cr} as the authoritative source."
    if label == "HVETask":
        return f"Hand the {cr} change package to HVE Core for research, re-planning and implementation."
    if label == "PlanStep":
        return "Revisit this plan step during HVE re-planning."
    if label == "Approval":
        return f"The approval of v{diff.from_version} is stale; re-review and approve v{diff.to_version}."
    if label == "ReviewFinding":
        return f"Re-assess this review finding against v{diff.to_version}."
    if label == "TestCase":
        if any("changed criterion" in e or "hard-codes" in e for e in item.evidence):
            return "Update the test to the new acceptance criteria, add boundary cases, and re-run."
        return "Re-run the test and confirm it still holds for the new version."
    if label == "CodeArtifact":
        changes = "; ".join(f"{c.kind} {c.old} -> {c.new}" for c in diff.constraint_changes)
        return f"Review {item.title} for: {changes or 'the changed behaviour'}."
    return "Review."


class _Collector:
    def __init__(self, store: GraphStore):
        self.store = store
        self.items: dict[str, ImpactItem] = {}

    def add(self, key: str, category: str, confidence: float, evidence: str, path: str | None = None) -> None:
        node = self.store.get_node(key)
        if node is None:
            return
        item = self.items.get(key)
        if item is None:
            item = self.items[key] = ImpactItem(key=key, label=node["label"], title=m.node_title(node),
                                                category=category, confidence=confidence)
        elif ORDER[category] < ORDER[item.category]:
            item.category = category
        item.confidence = round(max(item.confidence, confidence), 2)
        if evidence not in item.evidence:
            item.evidence.append(evidence)
        if path and path not in item.paths:
            item.paths.append(path)


def _old_size_patterns(sizes: list[int]) -> list[re.Pattern[str]]:
    pats = []
    for b in sizes:
        if b % 2**20 == 0:
            n = b // 2**20
            pats += [re.compile(rf"\b{n}\s*\*\s*(MB|MiB|1024\s*\*\s*1024)\b"), re.compile(rf"\b{n}\s*\*\s*\(?1024\s*\*\*\s*2")]
        pats.append(re.compile(rf"\b{b}\b"))
        if b % 2**20 == 0:
            pats.append(re.compile(rf"\b{(b // 2**20) * 10**6}\b"))      # decimal reading of the same MB value
    return pats


def analyse_impact(store: GraphStore, diff: ChangeDiff, constraints: list[Constraint] | None = None,
                   provider=None) -> ImpactReport:
    rid, old_key, new_key = diff.requirement_id, f"{diff.requirement_id}@v{diff.from_version}", \
        f"{diff.requirement_id}@v{diff.to_version}"
    if store.get_node(old_key) is None:
        raise KeyError(f"{old_key} not found in the graph")
    c = _Collector(store)
    affected = set(diff.criteria_affected)
    carried: list[TraceLink] = []
    stale_approvals: list[str] = []

    # ---------------------------------------------------------------- direct
    for edge, src in store.neighbors(old_key, [m.SUPPORTS], "in"):
        c.add(src["key"], "direct", 0.9, "Source document states the superseded wording.", f"{src['key']} SUPPORTS {old_key}")

    tasks = []
    for edge, task in store.neighbors(old_key, [m.ADDRESSED_BY], "out", ACTIVE):
        tasks.append((edge, task))
        backed = edge.get("status") in EVIDENCE_BACKED
        c.add(task["key"], "direct" if backed else "possible", 0.95 if backed else 0.5,
              f"Implements {rid} v{diff.from_version} ({edge.get('status')} {edge.get('link_source')} link).",
              f"{old_key} ADDRESSED_BY {task['key']}")
        carried.append(TraceLink(source_id=new_key, target_id=task["key"], rel_type=m.ADDRESSED_BY,
                                 link_source=edge.get("link_source", "carried"), confidence=edge.get("confidence", 1.0),
                                 evidence=f"carried from v{diff.from_version}: {edge.get('evidence')}",
                                 status=LinkStatus.STALE, creator="impact-analysis",
                                 stale_reason=f"{diff.cr_id}: implementation predates v{diff.to_version}",
                                 stale_evidence_hash=task.get("content_hash")))

    for edge, rf in store.neighbors(old_key, [m.CONCERNS], "in", ACTIVE):
        c.add(rf["key"], "direct", 0.7, f"Review finding scoped to {rid}.", f"{rf['key']} CONCERNS {old_key}")

    for edge, apr in store.neighbors(old_key, [m.APPROVES], "in"):
        if apr.get("decision") == "approved":
            c.add(apr["key"], "direct", 1.0, f"Approved v{diff.from_version} by {apr.get('approver')} "
                  f"({apr.get('role')}); the content hash changed.", f"{apr['key']} APPROVES {old_key}")
            stale_approvals.append(apr["key"])

    affected_tests: dict[str, bool] = {}
    for _, ac in store.neighbors(old_key, [m.HAS_CRITERION], "out"):
        ac_id = ac["criterion_id"]
        changed = ac_id in affected
        removed = ac_id in diff.criteria_removed
        for edge, test in store.neighbors(ac["key"], [m.VERIFIES], "in", ACTIVE):
            backed = edge.get("status") in EVIDENCE_BACKED
            conf = (0.95 if changed else 0.6) * (1.0 if backed else 0.75)
            c.add(test["key"], "direct" if backed else "possible", conf,
                  f"Verifies {'changed criterion' if changed else 'unchanged criterion'} {ac_id} "
                  f"({edge.get('status')} {edge.get('link_source')} link).",
                  f"{test['key']} VERIFIES {ac['key']}")
            affected_tests[test["key"]] = affected_tests.get(test["key"], False) or changed
            if not removed:
                carried.append(TraceLink(
                    source_id=test["key"], target_id=m.ac_key(ac_id, diff.to_version), rel_type=m.VERIFIES,
                    link_source=edge.get("link_source", "carried"), confidence=edge.get("confidence", 1.0),
                    evidence=f"carried from v{diff.from_version}: {edge.get('evidence')}",
                    status=LinkStatus.STALE if changed else LinkStatus(edge.get("status", "proposed")),
                    creator="impact-analysis",
                    stale_reason=f"{diff.cr_id} changed {ac_id}" if changed else None,
                    stale_evidence_hash=test.get("content_hash") if changed else None))

    # ---------------------------------------------------------------- indirect
    own_files: set[str] = set()
    for edge, task in tasks:
        for _, step in store.neighbors(task["key"], [m.HAS_PLAN_STEP], "out"):
            cites = rid in (step.get("requirement_ids") or []) or \
                (edge.get("evidence") or "").startswith(f"{step['step_id']}:")
            if not cites:
                continue
            c.add(step["key"], "indirect", 0.85, f"Plan step of {task['task_id']} that cites {rid}.",
                  f"{task['key']} HAS_PLAN_STEP {step['key']}")
            for medge, code in store.neighbors(step["key"], [m.MODIFIES], "out", ACTIVE):
                own_files.add(code["key"])
                backed = medge.get("status") in EVIDENCE_BACKED
                c.add(code["key"], "indirect" if backed else "possible", 0.85 if backed else 0.6,
                      f"Changed or planned by {step['step_id']} ({medge.get('status')}: {medge.get('evidence')}).",
                      f"{step['key']} MODIFIES {code['key']}")
        for tedge, code in store.neighbors(task["key"], [m.TOUCHES_FILE], "out", ACTIVE):
            if code["key"] not in own_files:
                c.add(code["key"], "possible", 0.35, f"Touched by {task['task_id']} for other requirements.",
                      f"{task['key']} TOUCHES_FILE {code['key']}")

    for tkey, changed in affected_tests.items():
        for _, code in store.neighbors(tkey, [m.TESTS], "out"):
            c.add(code["key"], "indirect", 0.75 if changed else 0.5, f"Imported by affected test {store.get_node(tkey)['name']}.",
                  f"{tkey} TESTS {code['key']}")

    # ---------------------------------------------------------------- deterministic rule hits
    old_sizes = next((cc.old_values for cc in diff.constraint_changes if cc.kind == "max-size"), [])
    new_sizes = next((cc.new_values for cc in diff.constraint_changes if cc.kind == "max-size"), [])
    new_types = next((frozenset(cc.new_values) for cc in diff.constraint_changes if cc.kind == "file-types"), None)
    old_durations = next((sorted(set(cc.old_values) - set(cc.new_values))
                          for cc in diff.constraint_changes if cc.kind == "duration"), [])
    for con in constraints or []:
        key = m.code_key(con.artifact)
        if con.kind == "max-size" and old_sizes:
            value = con.size if con.size is not None else (con.size_text[0] if con.size_text else None)
            decimal_old = {s // 2**20 * 10**6 for s in old_sizes if s % 2**20 == 0}
            if value in old_sizes or value in decimal_old:
                c.add(key, "possible", 0.8, f"Declares the old limit: {con.raw}.", f"rule: {con.location}")
            elif value not in new_sizes:
                c.add(key, "possible", 0.6, f"Declares a limit that differs from the new one: {con.raw}.", f"rule: {con.location}")
        if con.kind == "file-types" and new_types is not None and con.types != new_types:
            c.add(key, "possible", 0.8, f"Allowed file types differ from v{diff.to_version}: {con.raw}.", f"rule: {con.location}")

        if con.kind == "duration" and old_durations and con.seconds in old_durations:
            c.add(key, "possible", 0.75, f"Declares the old duration: {con.raw}.", f"rule: {con.location}")

    pats = _old_size_patterns(old_sizes)
    if pats:
        for t in store.nodes("TestCase"):
            hits = [lit for lit in (t.get("literals") or []) if any(p.search(lit) for p in pats)]
            if hits:
                c.add(t["key"], "possible", 0.7, f"Hard-codes the old limit: {', '.join(hits)}.", "rule: test literal")
    # a test whose name or literals state the old duration ("seven_days", "7 days", timedelta(days=7))
    dpats = [re.compile(p) for s in old_durations for p in duration_text_patterns(s)]
    if dpats:
        for t in store.nodes("TestCase"):
            texts = [t.get("name", "").replace("_", " ")] + list(t.get("literals") or [])
            hits = [x for x in texts if any(p.search(x) for p in dpats)]
            if hits:
                c.add(t["key"], "possible", 0.65, f"States the old duration: {hits[0]}.", "rule: test name or literal")

    # ---------------------------------------------------------------- finish
    items = sorted(c.items.values(), key=lambda i: (ORDER[i.category], -i.confidence, i.title))
    for n, i in enumerate(items, 1):
        i.rank = n
        i.reviewer = _reviewer(i.label, i.title)
        i.recommended_action = _action(i, diff)

    changes = "; ".join(f"{cc.kind}: {cc.old} -> {cc.new}" for cc in diff.constraint_changes) or "wording changed"
    summary = (f"{diff.cr_id} changes {rid} v{diff.from_version} -> v{diff.to_version} ({changes}). "
               f"Criteria modified: {', '.join(diff.criteria_modified) or 'none'}; added: "
               f"{', '.join(diff.criteria_added) or 'none'}; removed: {', '.join(diff.criteria_removed) or 'none'}.")

    if provider is not None and getattr(provider, "name", "offline") != "offline" and items:
        explained = provider.explain_impact(
            f"{summary}\nOld: {diff.old_statement}\nNew: {diff.new_statement}",
            [LinkText(id=i.key, text=f"[{i.label}] {i.title}: {' '.join(i.evidence)}") for i in items])
        for i in items:
            if i.key in explained:
                i.explanation, i.explanation_source = explained[i.key], getattr(provider, "name", "ai")
    return ImpactReport(diff=diff, items=items, carried_links=carried, stale_approvals=stale_approvals, summary=summary)
