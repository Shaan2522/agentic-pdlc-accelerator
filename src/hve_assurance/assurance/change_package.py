"""HVE-compatible change package (spec Feature 15).

The package states WHAT changed, WHAT may be affected and WHAT must be true when done. HVE Core stays
responsible for repository research, the final technical plan, exact file selection, implementation,
test modification, code review and follow-up (the HVE boundary). Candidate files/components/tests are
candidates, ranked by the impact analysis, not instructions.
"""

from __future__ import annotations

from pathlib import PurePosixPath

from hve_assurance.assurance.impact import ImpactReport
from hve_assurance.ingest.cr_parser import ParsedChangeRequest
from hve_assurance.models import RequirementVersion, utcnow

LAYER = [("frontend/", "UI"), ("web/", "UI"), ("ui/", "UI"), ("api/", "API contract"), ("tests/", "Tests")]


def component_name(path: str) -> str:
    layer = next((name for prefix, name in LAYER if path.startswith(prefix)), "Service")
    stem = PurePosixPath(path).stem.replace("_", " ").replace("-", " ")
    return f"{layer}: {stem}"


def _validations(report: ImpactReport, new: RequirementVersion) -> list[str]:
    out = []
    for cc in report.diff.constraint_changes:
        if cc.kind == "max-size":
            out.append(f"Boundary tests at exactly {cc.new} and just above it; confirm {cc.old} is no longer the limit")
        if cc.kind == "file-types":
            added = sorted(set(cc.new_values) - set(cc.old_values))
            removed = sorted(set(cc.old_values) - set(cc.new_values))
            out.append(f"File-type validation by MIME type and extension for {cc.new}")
            if added:
                out.append(f"Security scanning and parsing verified for newly allowed types: {', '.join(t.upper() for t in added)}")
            if removed:
                out.append(f"Rejection verified for no-longer-allowed types: {', '.join(t.upper() for t in removed)}")
    if any(i.label == "CodeArtifact" and i.title.endswith((".yaml", ".yml", ".json")) for i in report.items):
        out.append("API contract (OpenAPI) matches the implemented limits and media types")
    out.append("Re-run every affected test from JUnit and attach the results")
    return list(dict.fromkeys(out))


def build_package(cr: ParsedChangeRequest, old: RequirementVersion, new: RequirementVersion,
                  report: ImpactReport, open_contradictions: list[str] | None = None) -> dict:
    diff = report.diff
    code = [i for i in report.items if i.label == "CodeArtifact"]
    tests = [i for i in report.items if i.label == "TestCase"]
    criteria = {ac.id: ac for ac in new.acceptance_criteria}
    dod = [f"{ac_id}: {criteria[ac_id].text} - verified by a passing, linked test"
           for ac_id in diff.criteria_modified + diff.criteria_added if ac_id in criteria]
    dod += ["All linked tests pass (JUnit evidence re-ingested into HVE Assurance)",
            "No open contradictions between the requirement, configuration, API contract and UI",
            f"{diff.requirement_id} v{diff.to_version} approved by the product owner (content-hash bound)"]
    return {
        "change_request_id": cr.cr_id,
        "requirement_id": diff.requirement_id,
        "from_version": diff.from_version,
        "to_version": diff.to_version,
        "old_requirement": old.statement,
        "new_requirement": new.statement,
        "reason": cr.reason,
        "requestor": cr.requestor,
        "category": diff.category,
        "constraint_changes": [{"kind": c.kind, "old": c.old, "new": c.new} for c in diff.constraint_changes],
        "affected_criteria": diff.criteria_affected,
        "criteria": [{"id": ac.id, "text": ac.text, "kind": ac.kind,
                      "change": "modified" if ac.id in diff.criteria_modified else
                      "added" if ac.id in diff.criteria_added else "unchanged"} for ac in new.acceptance_criteria],
        "candidate_components": list(dict.fromkeys(component_name(i.title) for i in code)),
        "candidate_files": [{"path": i.title, "impact": i.category, "confidence": i.confidence, "why": i.evidence[0],
                             "origin": i.origin} for i in code],
        "documents_to_update": [{"path": i.title, "why": i.evidence[0], "origin": i.origin,
                                 "action": i.recommended_action}
                                for i in report.items if i.label in ("Document", "File")],
        "tests_to_review": [{"test": i.title, "impact": i.category, "action": i.recommended_action} for i in tests],
        "hve_tasks": [i.title for i in report.items if i.label == "HVETask"],
        "stale_approvals": [i.title for i in report.items if i.label == "Approval"],
        "open_contradictions": open_contradictions or [],
        "open_questions": cr.open_questions,
        "required_validations": _validations(report, new),
        "definition_of_done": dod,
        "hve_boundary": ("Candidates only. HVE Core owns repository research, the final technical plan, exact file "
                         "selection, implementation, test changes, code review and follow-up."),
        "trust_note": "Items are ranked by deterministic graph evidence and rules; any AI text is labelled as such.",
        "generated_at": utcnow().isoformat(),
        "source_documents": [cr.path, old.source or ""],
    }


def render_markdown(pkg: dict) -> str:
    """Render as a task description for HVE Core's rpi-research phase."""
    lines = [f"# Change package {pkg['change_request_id']}: {pkg['requirement_id']} "
             f"v{pkg['from_version']} -> v{pkg['to_version']}", "",
             "> Generated by HVE Assurance. Use as the input to `rpi-research`. "
             "Candidates are evidence-ranked suggestions; HVE Core decides the final plan and files.", "",
             "## Requirement change", "", f"- **Old (v{pkg['from_version']}):** {pkg['old_requirement']}",
             f"- **New (v{pkg['to_version']}):** {pkg['new_requirement']}", f"- **Reason:** {pkg['reason']}",
             f"- **Requested by:** {pkg['requestor']} · category: {pkg['category']}", ""]
    if pkg["constraint_changes"]:
        lines += ["| Constraint | Old | New |", "|---|---|---|"]
        lines += [f"| {c['kind']} | {c['old']} | {c['new']} |" for c in pkg["constraint_changes"]]
        lines.append("")
    lines += ["## Acceptance criteria", ""]
    lines += [f"- **{c['id']}** ({c['change']}, {c['kind']}): {c['text']}" for c in pkg["criteria"]]
    lines += ["", "## Candidate files (ranked)", "", "| File | Impact | Confidence | Why |", "|---|---|---|---|"]
    lines += [f"| `{f['path']}` | {f['impact']} | {f['confidence']:.2f} | {f['why']} |" for f in pkg["candidate_files"]]
    if pkg.get("documents_to_update"):
        lines += ["", "## Documents to update", ""]
        lines += [f"- `{d['path']}`{' (agent-proposed, citation verified)' if d['origin'] == 'agent' else ''}: "
                  f"{d['why']}" for d in pkg["documents_to_update"]]
    lines += ["", "**Components:** " + (", ".join(pkg["candidate_components"]) or "none"), "",
              "## Tests to review", ""]
    lines += [f"- `{t['test']}` ({t['impact']}): {t['action']}" for t in pkg["tests_to_review"]] or ["- none"]
    if pkg["open_contradictions"]:
        lines += ["", "## Open contradictions against the new version", ""]
        lines += [f"- {c}" for c in pkg["open_contradictions"]]
    lines += ["", "## Open questions", ""] + ([f"- {q}" for q in pkg["open_questions"]] or ["- none"])
    lines += ["", "## Required validations", ""] + [f"- [ ] {v}" for v in pkg["required_validations"]]
    lines += ["", "## Definition of done", ""] + [f"- [ ] {d}" for d in pkg["definition_of_done"]]
    lines += ["", "## Context", "", f"- Existing HVE tasks: {', '.join(pkg['hve_tasks']) or 'none'}",
              f"- Stale approvals: {', '.join(pkg['stale_approvals']) or 'none'}",
              f"- HVE boundary: {pkg['hve_boundary']}", ""]
    return "\n".join(lines)
