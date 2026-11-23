"""HVE orchestrator: handoff files, RPI progress and the closure verdict (deterministic, never approves)."""

from types import SimpleNamespace

from hve_assurance import hve_orchestrator as orch


def _summary(*reasons):
    return SimpleNamespace(reasons=list(reasons))


def _row(cid, result="passed", status="green", reasons=""):
    return SimpleNamespace(criterion_id=cid, latest_result=result, criterion_status=status, criterion_reasons=reasons,
                           test_cases=f"test_{cid}")


ALL_PHASES = {"research": ["r.md"], "plan": ["p.md"], "changes": ["c.md"], "review": ["v.md"]}


def _check(**kw):
    args = dict(cr_id="CR-9", requirement_id="REQ-1", version=2, progress=ALL_PHASES, summary=_summary(),
                rows=[_row("AC-1")], items=[], before={}, after={}, findings=[])
    args.update(kw)
    checks, verdict = orch.closure_checks(**args)
    return {c.id: c for c in checks}, verdict


def test_everything_in_place_is_closed():
    checks, verdict = _check()
    assert verdict == "closed" and all(c.status == "pass" for c in checks.values())


def test_missing_approval_waits_for_a_person():
    checks, verdict = _check(summary=_summary("AMBER: requirement not approved"))
    assert verdict == "awaiting-human" and checks["approval"].status == "human"
    checks, verdict = _check(summary=_summary("RED: stale approval by pat.po (v1)"))
    assert verdict == "awaiting-human" and checks["approval"].details == ["stale approval by pat.po (v1)"]


def test_each_gap_keeps_the_change_open():
    cases = {
        "rpi": dict(progress={**ALL_PHASES, "review": []}),
        "criteria": dict(rows=[_row("AC-1", result="failed", status="red", reasons="RED: failing test t")]),
        "stale": dict(summary=_summary("RED: stale implementation link to TASK:T-1")),
        "contradictions": dict(summary=_summary("RED: unresolved contradiction CONFLICT-1")),
        "review": dict(summary=_summary("RED: unresolved review finding RV-9")),
    }
    for check_id, kw in cases.items():
        checks, verdict = _check(**kw)
        assert verdict == "open" and checks[check_id].status == "fail", check_id
    checks, _ = _check(rows=[_row("AC-1", status="amber", reasons="AMBER: test link t only proposed (rule)")])
    assert checks["criteria"].status == "fail"                       # a proposed link is not evidence yet


def test_files_confirmed_as_affected_must_change_candidates_only_warn():
    items = [orch.ImpactView("FILE:a", "Document", "a.md", "confirmed", "a.md", "possible"),
             orch.ImpactView("CODE:b", "CodeArtifact", "b.py", "proposed", "b.py", "indirect"),
             orch.ImpactView("CODE:c", "CodeArtifact", "c.py", "not-affected", "c.py", "direct"),
             orch.ImpactView("CODE:d", "CodeArtifact", "d.py", "proposed", "d.py", "direct")]
    same = {"a.md": "1", "b.py": "2", "c.py": "3", "d.py": "4"}
    checks, verdict = _check(items=items, before=same, after=same)
    assert verdict == "open" and checks["files"].status == "fail"
    assert len(checks["files"].details) == 2 and "c.py" not in " ".join(checks["files"].details)
    assert checks["candidates"].status == "warn" and not checks["candidates"].blocking
    checks, verdict = _check(items=items, before=same, after={**same, "a.md": "9", "d.py": "8"})
    assert verdict == "closed" and checks["candidates"].status == "warn"


def test_outdated_source_is_advisory():
    finding = SimpleNamespace(kind="source-outdated", artifact_ids=["REQ-1"], message="update the BRD", finding_id="F")
    checks, verdict = _check(findings=[finding])
    assert verdict == "closed" and checks["source"].status == "warn" and not checks["source"].blocking


def test_rpi_progress_matches_the_change_request_id_exactly(tmp_path):
    (tmp_path / ".copilot-tracking/plans/2026-11-24").mkdir(parents=True)
    (tmp_path / ".copilot-tracking/plans/2026-11-24/a-plan.md").write_text("* Change request: CR-9\n")
    (tmp_path / ".copilot-tracking/plans/2026-11-24/b-plan.md").write_text("Relates to CR-90 only\n")
    (tmp_path / ".copilot-tracking/research/2026-11-24").mkdir(parents=True)
    (tmp_path / ".copilot-tracking/research/2026-11-24/x-research.md").write_text("XCR-9 is another tracker\n")
    progress = orch.rpi_progress(tmp_path, "CR-9")
    assert progress == {"research": [], "plan": [".copilot-tracking/plans/2026-11-24/a-plan.md"], "changes": [],
                        "review": []}
    assert orch.stage(progress) == "plan" and orch.stage({p: [] for p in orch.PHASES}) == "handed-off"


def test_handoff_into_a_copied_workspace_leaves_the_source_alone(tmp_path):
    src = tmp_path / "src"
    (src / "pkg").mkdir(parents=True)
    (src / "pkg" / "m.py").write_text("X = 1\n")
    ws = orch.prepare_workspace(src, tmp_path / "ws")
    paths = orch.write_handoff(ws, "CR-9", {"change_request_id": "CR-9"}, "# Change package CR-9", "2026-11-23")
    assert paths == [".copilot-tracking/handoff/2026-11-23/cr-9-change-package.md",
                     ".copilot-tracking/handoff/2026-11-23/cr-9-change-package.json"]
    assert "Reference `CR-9`" in (ws / paths[0]).read_text() and not (src / ".copilot-tracking").exists()
    assert orch.prepare_workspace(src, ws) == ws                     # prepared once, reused afterwards
    snap = orch.snapshot(ws, ["pkg/m.py", "missing.py"])
    assert snap["missing.py"] is None and len(snap["pkg/m.py"]) == 64
