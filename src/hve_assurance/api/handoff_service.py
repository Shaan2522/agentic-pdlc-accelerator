"""HVE orchestration on the system of record: hand a change package to HVE Core and check closure.

See ``hve_orchestrator`` for the trust boundary: nothing here implements, approves or clears evidence.
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from hve_assurance import hve_orchestrator as orch
from hve_assurance.api.service import ChangeRequestConflict, build_projection, run_ingestion, safe_path
from hve_assurance.config import REPO_ROOT
from hve_assurance.db import repository as repo_db
from hve_assurance.db.models import (
    ArtifactRow,
    ChangePackageRow,
    ChangeRequestRow,
    HandoffRow,
    ImpactItemRow,
    Project,
)
from hve_assurance.models import utcnow
from hve_assurance.pipeline import resolve_repo

DEFAULT_WORKSPACE_ROOT = "build/hve_workspace"


def workspace_root() -> Path:
    """Where per-project workspaces are cloned (inside the project root; ``HVE_WORKSPACE_DIR`` overrides)."""
    return (REPO_ROOT / os.environ.get("HVE_WORKSPACE_DIR", DEFAULT_WORKSPACE_ROOT)).resolve()


def _rel(path: Path) -> str:
    return path.relative_to(REPO_ROOT).as_posix() if path.is_relative_to(REPO_ROOT) else str(path)


def workspace_for(session: Session, project: Project, actor: str) -> Path:
    """The repository HVE Core works in.

    A project with its own repository is used in place. A project on the bundled sample gets a clone under
    ``build/hve_workspace/<project>-<id>`` (``HVE_WORKSPACE_DIR``), which becomes its repository from then on
    (audited). The sample itself keeps its seeded defects, and a new database never reuses another one's clone."""
    if project.repo_path:
        return safe_path(project.repo_path)
    source = resolve_repo(safe_path(project.dataset_path))
    if source is None:
        raise ChangeRequestConflict("The project has no repository to hand off to")
    workspace = orch.prepare_workspace(source, workspace_root() / f"{project.id}-{uuid.uuid4().hex[:8]}")
    before = {"repo_path": None, "resolved": _rel(source)}
    project.repo_path = _rel(workspace)
    repo_db.audit(session, project.id, actor, "repository-workspace-created", "project", project.id, before=before,
                  after={"repo_path": project.repo_path},
                  comment="HVE Core works in this clone; the bundled sample repository is left unchanged.")
    return workspace


def impact_views(session: Session, project: Project, cr_row: ChangeRequestRow) -> list[orch.ImpactView]:
    items = list(session.scalars(select(ImpactItemRow).where(ImpactItemRow.change_request_id == cr_row.id)))
    test_files = {a.artifact_key: (a.payload or {}).get("file") for a in session.scalars(
        select(ArtifactRow).where(ArtifactRow.project_id == project.id, ArtifactRow.artifact_type == "test_case"))}
    out = []
    for it in items:
        file = it.title if it.label in orch.FILE_LABELS else test_files.get(it.artifact_key) if it.label == "TestCase" else None
        out.append(orch.ImpactView(it.artifact_key, it.label, it.title, it.status, file, it.category))
    return out


def get_change_request(session: Session, project: Project, cr_id: str) -> ChangeRequestRow:
    row = session.scalars(select(ChangeRequestRow).where(ChangeRequestRow.project_id == project.id,
                                                         ChangeRequestRow.cr_id == cr_id)).first()
    if row is None:
        raise LookupError(f"Change request {cr_id} not found")
    return row


def get_handoff(session: Session, project: Project, cr_row: ChangeRequestRow) -> HandoffRow | None:
    return session.scalars(select(HandoffRow).where(HandoffRow.project_id == project.id,
                                                    HandoffRow.change_request_id == cr_row.id)).first()


def hand_off(session: Session, project: Project, cr_row: ChangeRequestRow, actor: str) -> HandoffRow:
    """Write the change package into the workspace for HVE Core's rpi-research. Audited; done once per change."""
    if get_handoff(session, project, cr_row) is not None:
        raise ChangeRequestConflict(f"{cr_row.cr_id} has already been handed off to HVE Core")
    package = session.scalars(select(ChangePackageRow).where(ChangePackageRow.change_request_id == cr_row.id)).first()
    if package is None:
        raise ChangeRequestConflict(f"{cr_row.cr_id} has no change package")
    workspace = workspace_for(session, project, actor)
    paths = orch.write_handoff(workspace, cr_row.cr_id, package.payload, package.markdown, utcnow().date().isoformat())
    views = impact_views(session, project, cr_row)
    row = HandoffRow(project_id=project.id, change_request_id=cr_row.id, workspace=_rel(workspace),
                     handoff_paths=paths, base_commit=orch.head(workspace),
                     snapshot=orch.snapshot(workspace, [v.file for v in views if v.file]),
                     stage="handed-off", created_by=actor, created_at=utcnow())
    session.add(row)
    repo_db.audit(session, project.id, actor, "hve-handoff", "change_request", cr_row.cr_id,
                  after={"workspace": row.workspace, "files": paths, "base_commit": row.base_commit},
                  comment="Change package handed to HVE Core (rpi-research).")
    session.flush()
    return row


def _ingestion_provider(project_provider: str | None, requested: str | None) -> str | None:
    from hve_assurance.ai.llm import get_provider

    for name in (requested, project_provider):
        if name:
            try:
                get_provider(name)
                return name
            except ValueError:
                continue
    return None


def check_closure(session: Session, project: Project, cr_row: ChangeRequestRow, handoff: HandoffRow, actor: str,
                  provider_name: str | None = None) -> HandoffRow:
    """Re-ingest the workspace (HVE Core's RPI artifacts, code, tests, JUnit) and check the definition of done."""
    workspace = safe_path(handoff.workspace)
    latest = repo_db.latest_run(session, project.id)
    run = run_ingestion(session, project, _ingestion_provider(latest.provider if latest else None, provider_name))
    progress = orch.rpi_progress(workspace, cr_row.cr_id)
    projection = build_projection(session, project.id)
    summary = next((s for s in projection.summaries if s.requirement_id == cr_row.requirement_id), None)
    if summary is None:
        raise ChangeRequestConflict(f"{cr_row.requirement_id} is not a current requirement")
    rows = [r for r in projection.rows if r.requirement_id == cr_row.requirement_id]
    after = orch.snapshot(workspace, handoff.snapshot.keys())
    checks, verdict = orch.closure_checks(
        cr_id=cr_row.cr_id, requirement_id=cr_row.requirement_id, version=summary.version, progress=progress,
        summary=summary, rows=rows, items=impact_views(session, project, cr_row), before=handoff.snapshot,
        after=after, findings=projection.findings)
    before = {"stage": handoff.stage, "verdict": handoff.verdict}
    handoff.progress, handoff.stage = progress, orch.stage(progress)
    handoff.checks, handoff.verdict = orch.checks_as_dicts(checks), verdict
    handoff.checked_by, handoff.checked_at, handoff.run_id = actor, utcnow(), run.id
    repo_db.audit(session, project.id, actor, "hve-closure-check", "change_request", cr_row.cr_id, before=before,
                  after={"stage": handoff.stage, "verdict": verdict,
                         "open_checks": [c.id for c in checks if c.blocking and c.status != "pass"]})
    session.flush()
    return handoff
