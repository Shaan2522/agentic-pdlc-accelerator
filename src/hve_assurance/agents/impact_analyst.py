"""Impact analyst agent: looks for artifacts a requirement change affects that the graph does not know about.

The deterministic analysis (``assurance/impact.py``) only reaches what is linked in the graph or matched by its
constraint rules. Documentation, help-centre text, support replies or UI copy can still state the superseded
behaviour without any trace link. The agent reads the change and the current impact list, searches the
repository with read-only tools, and submits additional artifacts, each with a cited passage.

``review()`` is the gate: every cited passage must appear at the cited lines, the file must exist, and it must
not already be covered by the impact list. What passes becomes an impact item with category ``possible`` and
``origin="agent"``; like every impact item it stays ``proposed`` until a human confirms it or marks it not
affected. The agent never removes or re-categorises deterministic items.
"""

from __future__ import annotations

import re
from pathlib import Path

from pydantic import BaseModel, Field

from hve_assurance.agents.repo_tools import Citation, FileArgs, RepoFiles, SearchArgs
from hve_assurance.agents.runtime import Agent, NoArgs, Policy, Tool
from hve_assurance.assurance.impact import ORDER, ImpactItem, ImpactReport
from hve_assurance.assurance.units import duration_text_patterns
from hve_assurance.assurance.versioning import ChangeDiff
from hve_assurance.graph import mapping as m
from hve_assurance.graph.store import GraphStore

SYSTEM = """You are the Impact Analyst agent in a requirements-assurance tool. A requirement has changed and a
deterministic impact analysis has already listed the artifacts reached through the trace graph and its rules.
Your job: find OTHER artifacts in the repository that the change affects but the list does not contain -
for example documentation, help-centre or FAQ text, support replies, UI copy or configuration that still states
the superseded behaviour (old limits, old allowed values, old wording).

Procedure:
1. Call get_change and list_impact.
2. Use search_repo (regular expressions, case-insensitive) for the OLD values and phrasings, e.g. the old limit
   written in different ways, or statements that only the old values are allowed. Use read_file to confirm.
3. Ignore files already covered by the impact list, the requirement documents themselves, and historical HVE
   records under .copilot-tracking/ (they describe past work and are covered by the HVE task items).
4. Call submit once with each additional affected file: its path, why the change affects it, and at least one
   citation {path, line_start, line_end, quote} copied verbatim from the lines you read (without the "  12| "
   line-number prefix). Submit an empty list if nothing else is affected. Do not guess: an uncited or
   unverifiable item is discarded.

Your additions are proposals: they are verified against the files and reviewed by a human."""


class KeyArgs(BaseModel):
    key: str = Field(description="Graph node key from list_impact, e.g. REQ-014@v1 or CODE:src/app.py")


class AdditionalImpact(BaseModel):
    path: str = Field(description="Repository-relative path of the affected file")
    reason: str = Field(description="Why the change affects this file, in one or two sentences")
    evidence: list[Citation] = Field(min_length=1, description="Passages you read that state the old behaviour")


class ImpactAnalystOutput(BaseModel):
    additional: list[AdditionalImpact] = Field(default_factory=list)
    notes: str = ""


DOC_SUFFIXES = (".md", ".txt", ".html", ".rst")


class ImpactAnalyst(RepoFiles, Agent):
    name = "impact-analyst"
    system_prompt = SYSTEM
    output_model = ImpactAnalystOutput
    max_steps = 14
    max_tool_calls = 30

    def __init__(self, store: GraphStore, diff: ChangeDiff, report: ImpactReport, repo: Path | None, documents: list):
        self.init_files(repo, documents)
        self.store, self.diff, self.report = store, diff, report

    # ------------------------------------------------------------------ coverage of the current impact list
    def covered_paths(self) -> set[str]:
        covered = set(self.doc_paths)
        for i in self.report.items:
            covered.add(i.title)
            node = self.store.get_node(i.key) or {}
            for attr in ("path", "file", "source", "document"):
                if isinstance(node.get(attr), str):
                    covered.add(node[attr])
            if "::" in i.title:
                covered.add(i.title.split("::", 1)[0])
        return {self._norm_path(p) for p in covered}

    @staticmethod
    def _historical(path: str) -> bool:
        return path.startswith(".copilot-tracking/")

    # ------------------------------------------------------------------ tools (read-only)
    def get_change(self, _: NoArgs) -> dict:
        d = self.diff
        return {"change_request": d.cr_id, "requirement_id": d.requirement_id, "from_version": d.from_version,
                "to_version": d.to_version, "old_statement": d.old_statement, "new_statement": d.new_statement,
                "constraint_changes": [{"kind": c.kind, "old": c.old, "new": c.new} for c in d.constraint_changes],
                "criteria_modified": d.criteria_modified, "criteria_added": d.criteria_added,
                "criteria_removed": d.criteria_removed}

    def list_impact(self, _: NoArgs) -> dict:
        return {"items": [{"key": i.key, "label": i.label, "title": i.title, "category": i.category,
                           "why": i.evidence[0] if i.evidence else ""} for i in self.report.items],
                "covered_files": sorted(self.covered_paths())}

    def graph_neighbors(self, a: KeyArgs) -> dict:
        if self.store.get_node(a.key) is None:
            return {"error": f"unknown node {a.key!r}; use keys from list_impact"}
        out = []
        for direction in ("out", "in"):
            for edge, node in self.store.neighbors(a.key, None, direction):
                out.append({"direction": direction, "rel_type": edge.get("rel_type"), "status": edge.get("status"),
                            "key": node["key"], "label": node["label"], "title": m.node_title(node)})
        return {"key": a.key, "neighbors": out[:40], "total": len(out)}

    def tools(self) -> list[Tool]:
        return [
            Tool("get_change", "The change: old and new statement, constraint changes, changed criteria.", NoArgs,
                 self.get_change),
            Tool("list_impact", "The deterministic impact list and the files it already covers.", NoArgs,
                 self.list_impact),
            Tool("search_repo", "Regex search over repository files (code, tests, docs, HVE artifacts).", SearchArgs,
                 self.search_repo),
            Tool("read_file", "Read lines of a repository file.", FileArgs, self.read_file),
            Tool("graph_neighbors", "Trace-graph neighbours of a node.", KeyArgs, self.graph_neighbors),
        ]

    # ------------------------------------------------------------------ deterministic verification
    def review(self, output: dict | None, run_id: str = "") -> dict:
        """Verified additions become ``possible`` impact items (origin ``agent``); the rest is dropped."""
        if not output:
            return {"items": [], "dropped": [], "summary": {"impact-items": 0, "dropped": 0}}
        sub = ImpactAnalystOutput.model_validate(output)
        covered = self.covered_paths()
        changes = "; ".join(f"{c.kind} {c.old} -> {c.new}" for c in self.diff.constraint_changes) or "the new wording"
        items: list[ImpactItem] = []
        dropped: list[str] = []
        seen: set[str] = set()
        for add in sub.additional:
            path = self._norm_path(add.path)
            if path not in self.files:
                dropped.append(f"{path}: file not found")
                continue
            if path in covered or path in seen:
                dropped.append(f"{path}: already in the impact list")
                continue
            if self._historical(path):
                dropped.append(f"{path}: historical HVE record (covered by the HVE task item)")
                continue
            evidence = [self.verify_citation(c) for c in add.evidence]
            bad = [e for e in evidence if not e["verified"] or self._norm_path(e["path"]) != path]
            if bad:
                dropped.append(f"{path}: citation not verified ({bad[0].get('reason') or 'cites another file'})")
                continue
            seen.add(path)
            key = m.code_key(path)
            node = self.store.get_node(key)
            label = node["label"] if node else ("Document" if path.endswith(DOC_SUFFIXES) else "File")
            if node is None:
                key = f"FILE:{path}"
            cites = [f'{path}:{e["line_start"]} "{e["quote"][:160]}"' for e in evidence]
            items.append(ImpactItem(
                key=key, label=label, title=path, category="possible", confidence=0.5,
                evidence=[f"Agent-proposed (impact-analyst{', run ' + run_id if run_id else ''}): {add.reason.strip()}",
                          *(f"Cited: {c}" for c in cites)],
                paths=[f"agent: {c.split(' ', 1)[0]}" for c in cites],
                recommended_action=f"Update {path} for {self.diff.cr_id} ({changes}).",
                reviewer="content owner" if label == "Document" else "engineer (HVE Core)",
                origin="agent"))
        return {"items": items, "dropped": dropped,
                "summary": {"impact-items": len(items), "dropped": len(dropped)}}

    # ------------------------------------------------------------------ deterministic procedure (offline)
    def policy(self) -> Policy:
        change, impact = yield "Read the change and the current impact list.", [("get_change", {}), ("list_impact", {})]
        covered = set(impact["covered_files"])
        patterns = old_value_patterns(self.diff)
        if not patterns:
            yield "The change has no machine-readable old values to search for.", [
                ("submit", {"additional": [], "notes": "no constraint changes to search for"})]
            return
        results = yield (f"Search the repository for the old values ({len(patterns)} pattern(s))."), [
            ("search_repo", {"pattern": p, "scope": "all"}) for p in patterns]
        first_hit: dict[str, dict] = {}
        for res in results:
            for h in res.get("hits", []):
                path = h["path"]
                if path in covered or self._historical(path) or path in first_hit:
                    continue
                first_hit[path] = h
        additional = []
        for path, h in sorted(first_hit.items()):
            yield f"Confirm the passage in {path}.", [
                ("read_file", {"path": path, "start": max(1, h["line"] - 2), "end": h["line"] + 2})]
            additional.append(AdditionalImpact(
                path=path, reason=f"States the superseded behaviour ({', '.join(f'{c.kind} {c.old}' for c in self.diff.constraint_changes)}).",
                evidence=[Citation(path=path, line_start=h["line"], quote=h["text"])]).model_dump())
        yield (f"{len(additional)} additional file(s) state the old values." if additional else
               "No other file states the old values."), [
            ("submit", {"additional": additional, "notes": f"searched {len(patterns)} old-value pattern(s)"})]


def old_value_patterns(diff: ChangeDiff) -> list[str]:
    """Generic regexes for the superseded values: old size limits written as text or bytes, and statements
    that only the old file types are allowed."""
    pats: list[str] = []
    for cc in diff.constraint_changes:
        if cc.kind == "max-size":
            for b in cc.old_values:
                if b in cc.new_values:
                    continue
                if b % 2**20 == 0:
                    n = b // 2**20
                    pats.append(rf"\b{n}\s?(MB|MiB|megabytes?)\b")
                    pats.append(rf"\b{n * 10**6}\b")
                pats.append(rf"\b{b}\b")
        elif cc.kind == "file-types":
            old = sorted(set(cc.old_values))
            if set(cc.new_values) - set(old):          # the old set was exclusive and has grown
                alt = "|".join(re.escape(t) for t in old)
                pats.append(rf"\bonly\b[^.\n]{{0,40}}\b({alt})\b|\b({alt})\b[^.\n]{{0,40}}\bonly\b")
        elif cc.kind == "duration":
            for s in cc.old_values:
                if s not in cc.new_values:            # "7 days", "seven days", "one week", "168 hours", P7D ...
                    pats += duration_text_patterns(s)
    return list(dict.fromkeys(pats))


def merge_items(report: ImpactReport, items: list[ImpactItem]) -> None:
    """Append agent items and re-rank (category, then confidence); deterministic items are untouched."""
    report.items += items
    report.items.sort(key=lambda i: (ORDER[i.category], -i.confidence, i.title))
    for n, i in enumerate(report.items, 1):
        i.rank = n
