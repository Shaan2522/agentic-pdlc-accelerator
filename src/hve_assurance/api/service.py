"""Application services shared by the API (and later the CLI): ingestion into the system of record
and graph projection out of it."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session

from hve_assurance.ai.llm import get_provider
from hve_assurance.assurance import rtm
from hve_assurance.config import REPO_ROOT
from hve_assurance.db import repository as repo_db
from hve_assurance.db.models import Project, Run
from hve_assurance.graph.memory_store import MemoryGraphStore
from hve_assurance.ids import finding_id
from hve_assurance.models import Finding, Severity
from hve_assurance.pipeline import analyse, ingest_and_extract, ingest_repository, resolve_repo

DEFAULT_PROJECT = {"id": "KYC-POC", "name": "KYC document upload (synthetic PoC)",
                   "dataset_path": "data/kyc_poc", "repo_path": None}


class PathNotAllowed(ValueError):
    pass


def safe_path(path: str | None) -> Path | None:
    """Resolve a project path; only paths inside the project root are allowed."""
    if not path:
        return None
    p = Path(path)
    p = (REPO_ROOT / p).resolve() if not p.is_absolute() else p.resolve()
    if not p.is_relative_to(REPO_ROOT.resolve()):
        raise PathNotAllowed(f"Path must be inside the project root: {path}")
    if not p.exists():
        raise PathNotAllowed(f"Path does not exist: {path}")
    return p


def ensure_default_project(session: Session) -> Project:
    d = DEFAULT_PROJECT
    return repo_db.get_or_create_project(session, d["id"], d["name"], d["dataset_path"], d["repo_path"])


def run_ingestion(session: Session, project: Project, provider_name: str | None = None) -> Run:
    provider = get_provider(provider_name)
    dataset = safe_path(project.dataset_path)
    repo = resolve_repo(dataset, safe_path(project.repo_path))
    run_row = repo_db.start_run(session, project.id, provider.name, str(repo) if repo else None)

    scratch = MemoryGraphStore()
    run = ingest_and_extract(dataset, provider, scratch, project.id)
    repo_db.persist_documents(session, project.id, run.documents)
    changed = repo_db.persist_requirements(session, project.id, run.extraction.requirements)
    for rid in repo_db.missing_requirements(session, project.id, {r.id for r in run.extraction.requirements}):
        run.findings.append(Finding(finding_id=finding_id("SRC", "removed", rid), kind="requirement-removed-from-source",
                                    message=f"{rid} is no longer found in the source documents.",
                                    severity=Severity.MEDIUM, artifact_ids=[rid]))

    ingest_repository(run, repo, provider, scratch, project.id)
    analyse(run, provider)
    repo_db.persist_artifacts(session, project.id, run_row.id, {
        "hve_task": run.hve.tasks, "plan_step": run.hve.steps, "review_finding": run.hve.review_findings,
        "code": run.scan.code, "test_case": run.scan.tests, "test_execution": run.executions})
    repo_db.persist_links(session, project.id, run.linking.links)
    repo_db.persist_findings(session, project.id, run_row.id, run.findings)
    repo_db.persist_quality(session, project.id, run_row.id, run.quality)
    repo_db.finish_run(run_row, {
        "requirements": len(run.extraction.requirements), "new_versions": changed,
        "hve_tasks": len(run.hve.tasks), "tests": len(run.scan.tests), "executions": len(run.executions),
        "links": len(run.linking.links), "findings": len(run.findings), "git_commits": run.git_commits,
        "contradictions": sum(1 for f in run.findings if f.kind == "contradiction"),
        "llm_calls": getattr(provider, "calls", 0), "llm_warnings": len(getattr(provider, "warnings", [])),
        "repo": repo.relative_to(REPO_ROOT).as_posix() if repo and repo.is_relative_to(REPO_ROOT) else (str(repo) if repo else None)})
    session.flush()
    return run_row


@dataclass
class Projection:
    store: MemoryGraphStore
    findings: list[Finding]
    rows: list[rtm.RTMRow]
    summaries: list[rtm.RequirementSummary]


def build_projection(session: Session, project_id: str) -> Projection:
    store = repo_db.project_graph(session, project_id, MemoryGraphStore())
    findings = repo_db.active_findings(session, project_id)
    rows, summaries = rtm.build_rtm(store, findings)
    return Projection(store, findings, rows, summaries)
