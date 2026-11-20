"""FastAPI application: REST API for the React frontend (and anything else).

Run:  hve-assurance serve        (or: uvicorn hve_assurance.api.app:app --reload)
Docs: http://localhost:8000/docs
"""

from __future__ import annotations

import csv
import io
import logging
from collections import Counter
from collections.abc import Iterator
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.orm import Session

from hve_assurance import __version__
from hve_assurance.api import schemas as s
from hve_assurance.api.service import (
    PathNotAllowed,
    Projection,
    build_projection,
    ensure_default_project,
    run_ingestion,
    safe_path,
)
from hve_assurance.config import REPO_ROOT, load_settings
from hve_assurance.db import repository as repo_db
from hve_assurance.assurance.coverage import coverage_report
from hve_assurance.db.models import AuditLog, FindingRow, Project, QualityAssessmentRow, Run, SourceDocument, TraceLinkRow
from hve_assurance.db.session import Database, describe, ping
from hve_assurance.graph import mapping as m
from hve_assurance.graph.store import within_hops
from hve_assurance.models import utcnow

log = logging.getLogger("hve_assurance.api")
WEB_DIST = REPO_ROOT / "web" / "dist"
LINK_REVIEWABLE = {"proposed", "confirmed", "rejected"}


def create_app(database: Database | None = None, auto_migrate: bool = True, seed: bool = True) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        db = database or Database()
        if not ping(db.engine):
            info = describe(db.engine)
            raise RuntimeError(
                f"Cannot connect to the {info['backend']} database '{info['database']}' on {info['host']}. "
                "Check DATABASE_URL in .env, or set HVE_DATABASE_URL=sqlite:///.workspace/hve_assurance.db "
                "to run on the local SQLite fallback.")
        if auto_migrate:
            db.migrate()
        if seed:
            with db.session() as session:
                ensure_default_project(session)
        app.state.db = db
        info = describe(db.engine)
        if info["fallback"]:
            log.warning("Running on the SQLite fallback database (%s); PostgreSQL is the target.", info["database"])
        yield
        db.engine.dispose()

    app = FastAPI(title="HVE Assurance API", version=__version__, lifespan=lifespan,
                  description="Requirement traceability and change-impact intelligence for Microsoft HVE Core. "
                              "AI proposes, deterministic evidence verifies, humans approve.")
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                       allow_methods=["*"], allow_headers=["*"])
    _routes(app)
    if WEB_DIST.exists():
        app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            file = (WEB_DIST / path).resolve()
            if path and file.is_file() and file.is_relative_to(WEB_DIST.resolve()):
                return FileResponse(file)
            return FileResponse(WEB_DIST / "index.html")
    return app


# ------------------------------------------------------------------------------ dependencies


def get_session(request: Request) -> Iterator[Session]:
    with request.app.state.db.session() as session:
        yield session


def get_project(project_id: str, session: Session = Depends(get_session)) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise HTTPException(404, f"Project {project_id} not found")
    return project


def _run_out(run: Run | None) -> s.RunOut | None:
    if run is None:
        return None
    return s.RunOut(id=run.id, started_at=run.started_at.isoformat(),
                    finished_at=run.finished_at.isoformat() if run.finished_at else None, provider=run.provider,
                    status=run.status, repo_path=run.repo_path, summary=run.summary or {})


def _link_info(edge: dict) -> s.LinkInfo:
    return s.LinkInfo(id=edge.get("link_id"), rel_type=edge["rel_type"], status=edge.get("status", ""),
                      link_source=edge.get("link_source"), confidence=edge.get("confidence"),
                      evidence=edge.get("evidence"), human_decision=edge.get("human_decision"),
                      decided_by=edge.get("decided_by"))


def _require_ingested(session: Session, project: Project) -> Projection:
    if repo_db.latest_run(session, project.id) is None:
        raise HTTPException(409, "Project has not been ingested yet. POST /api/projects/{id}/runs first.")
    return build_projection(session, project.id)


def _node_title(node: dict) -> str:
    label = node["label"]
    if label == "Requirement":
        return f"{node['requirement_id']} v{node['version']}"
    if label == "AcceptanceCriterion":
        return node["criterion_id"]
    if label == "HVETask":
        return node["task_id"]
    if label == "PlanStep":
        return f"{node['task_id']} {node['step_id']}"
    if label == "CodeArtifact":
        return node["path"]
    if label == "TestCase":
        return node["name"]
    if label == "TestExecution":
        return f"{node['outcome']}"
    if label == "ReviewFinding":
        return node["finding_id"]
    if label == "Source":
        return node["document"]
    return node["key"]


def _node_subtitle(node: dict) -> str | None:
    label = node["label"]
    return {"Requirement": node.get("statement"), "AcceptanceCriterion": node.get("text"),
            "HVETask": node.get("title"), "PlanStep": node.get("title"), "TestCase": node.get("file"),
            "ReviewFinding": node.get("title"), "TestExecution": node.get("executed_at")}.get(label)


def _node_status(node: dict) -> str | None:
    label = node["label"]
    if label == "TestExecution":
        return node.get("outcome")
    if label == "Requirement":
        return node.get("review_status")
    if label == "ReviewFinding":
        return node.get("severity")
    if label == "HVETask":
        return node.get("review_outcome")
    return None


# ------------------------------------------------------------------------------ routes


def _routes(app: FastAPI) -> None:  # noqa: C901 - route table
    @app.get("/api/health", response_model=s.Health, tags=["system"])
    def health(request: Request):
        db: Database = request.app.state.db
        info = describe(db.engine)
        ok = ping(db.engine)
        settings = load_settings()
        return s.Health(status="ok" if ok else "degraded", database_backend=info["backend"], database_ok=ok,
                        database_fallback=info["fallback"], llm_provider=settings.llm_provider,
                        available_providers=settings.available_providers(),
                        graph_backend="memory-projection", version=__version__)

    # ---- projects / runs
    @app.get("/api/projects", response_model=list[s.ProjectOut], tags=["projects"])
    def list_projects(session: Session = Depends(get_session)):
        return [s.ProjectOut(id=p.id, name=p.name, dataset_path=p.dataset_path, repo_path=p.repo_path,
                             last_run=_run_out(repo_db.latest_run(session, p.id)))
                for p in session.scalars(select(Project).order_by(Project.id))]

    @app.post("/api/projects", response_model=s.ProjectOut, status_code=201, tags=["projects"])
    def create_project(body: s.ProjectCreate, session: Session = Depends(get_session)):
        if session.get(Project, body.id):
            raise HTTPException(409, f"Project {body.id} already exists")
        try:
            safe_path(body.dataset_path)
            safe_path(body.repo_path)
        except PathNotAllowed as exc:
            raise HTTPException(422, str(exc)) from exc
        p = repo_db.get_or_create_project(session, body.id, body.name, body.dataset_path, body.repo_path)
        return s.ProjectOut(id=p.id, name=p.name, dataset_path=p.dataset_path, repo_path=p.repo_path)

    @app.post("/api/projects/{project_id}/runs", response_model=s.RunOut, status_code=201, tags=["projects"])
    def ingest(body: s.IngestRequest | None = None, project: Project = Depends(get_project),
               session: Session = Depends(get_session)):
        try:
            run = run_ingestion(session, project, body.provider if body else None)
        except (PathNotAllowed, FileNotFoundError, ValueError) as exc:
            raise HTTPException(422, str(exc)) from exc
        except NotImplementedError as exc:
            raise HTTPException(501, str(exc)) from exc
        return _run_out(run)

    @app.get("/api/projects/{project_id}/runs", response_model=list[s.RunOut], tags=["projects"])
    def list_runs(project: Project = Depends(get_project), session: Session = Depends(get_session)):
        runs = session.scalars(select(Run).where(Run.project_id == project.id).order_by(Run.id.desc()))
        return [_run_out(r) for r in runs]

    # ---- dashboard
    @app.get("/api/projects/{project_id}/dashboard", response_model=s.Dashboard, tags=["assurance"])
    def dashboard(project: Project = Depends(get_project), session: Session = Depends(get_session)):
        proj = _require_ingested(session, project)
        store = proj.store
        reqs = [n for n in m.current_requirements(store) if n.get("review_status") != "rejected"]
        current_acs = [n for n in store.nodes("AcceptanceCriterion") if n.get("is_current")]
        missing = sorted(a["criterion_id"] for a in current_acs if a.get("origin") == "source"
                         and not store.neighbors(a["key"], [m.VERIFIES], "in", ["proposed", "confirmed", "verified"]))
        failing = sorted({t["name"] for t in store.nodes("TestCase")
                          for _, e in store.neighbors(t["key"], [m.EXECUTES], "in")
                          if e.get("outcome") in ("failed", "error")})
        orphans = sorted(f.artifact_ids[0] for f in proj.findings if f.kind == "orphan-test" and f.artifact_ids)
        link_rows = session.scalars(select(TraceLinkRow).where(TraceLinkRow.project_id == project.id,
                                                               TraceLinkRow.active.is_(True))).all()
        impl = sum(1 for r in reqs if store.neighbors(r["key"], [m.ADDRESSED_BY], "out",
                                                     ["proposed", "confirmed", "verified"]))
        counts = Counter(x.assurance_status.value for x in proj.summaries)
        current_versions = {(r["requirement_id"], r["version"]) for r in reqs}
        scores = [q.score for q in session.scalars(select(QualityAssessmentRow).where(
            QualityAssessmentRow.project_id == project.id)) if (q.requirement_id, q.version) in current_versions]
        return s.Dashboard(
            project_id=project.id, last_run=_run_out(repo_db.latest_run(session, project.id)),
            requirements_total=len(reqs),
            requirements_approved=sum(1 for r in reqs if r.get("review_status") == "approved"),
            requirements_with_provenance=sum(1 for r in reqs if r.get("src_line_start")),
            requirements_with_implementation=impl,
            requirements_ai_proposed=sum(1 for r in reqs if r.get("classification") == "ai-proposed"),
            status=s.CountBy(**counts), criteria_total=len(current_acs),
            criteria_generated=sum(1 for a in current_acs if a.get("origin") == "generated"),
            criteria_with_tests=sum(x.criteria_with_tests for x in proj.summaries),
            criteria_passing=sum(x.criteria_passing for x in proj.summaries),
            missing_tests=missing, failing_tests=failing, orphan_tests=orphans,
            tests_total=len(store.nodes("TestCase")),
            links_by_status=dict(Counter(r.status for r in link_rows)),
            links_by_type=dict(Counter(r.rel_type for r in link_rows)),
            findings_by_severity=dict(Counter(f.severity.value for f in proj.findings)),
            hve_tasks=len(store.nodes("HVETask")),
            contradictions=sum(1 for f in proj.findings if f.kind == "contradiction"),
            unit_ambiguities=sum(1 for f in proj.findings if f.kind == "unit-ambiguity"),
            quality_average=round(sum(scores) / len(scores), 1) if scores else None,
            quality_flagged=sum(1 for x in scores if x < 85))

    # ---- requirements
    def _list_items(session: Session, project: Project, proj: Projection) -> list[s.RequirementListItem]:
        summaries = {x.requirement_id: x for x in proj.summaries}
        rows = repo_db.requirement_rows(session, project.id)
        n_versions = Counter(r.requirement_id for r in rows)
        out = []
        for r in rows:
            if not r.is_current:
                continue
            summ = summaries.get(r.requirement_id)
            out.append(s.RequirementListItem(
                requirement_id=r.requirement_id, version=r.version, statement=r.statement, req_type=r.req_type,
                classification=r.classification, confidence=r.confidence, review_status=r.review_status,
                source=f"{r.src_document} §{r.src_section} L{r.src_line_start}-{r.src_line_end}"
                if r.src_line_start else None,
                assurance_status=summ.assurance_status.value if summ else "red",
                criteria_total=summ.criteria_total if summ else len(r.criteria),
                criteria_with_tests=summ.criteria_with_tests if summ else 0,
                criteria_passing=summ.criteria_passing if summ else 0, versions=n_versions[r.requirement_id]))
        return out

    @app.get("/api/projects/{project_id}/requirements", response_model=list[s.RequirementListItem],
             tags=["assurance"])
    def list_requirements(project: Project = Depends(get_project), session: Session = Depends(get_session)):
        return _list_items(session, project, _require_ingested(session, project))

    @app.get("/api/projects/{project_id}/requirements/{requirement_id}", response_model=s.RequirementDetail,
             tags=["assurance"])
    def requirement_detail(requirement_id: str, context: int = Query(3, ge=0, le=20),
                           project: Project = Depends(get_project), session: Session = Depends(get_session)):
        proj = _require_ingested(session, project)
        store = proj.store
        item = next((i for i in _list_items(session, project, proj) if i.requirement_id == requirement_id), None)
        if item is None:
            raise HTTPException(404, f"Requirement {requirement_id} not found")
        rows = [r for r in repo_db.requirement_rows(session, project.id) if r.requirement_id == requirement_id]
        current = next(r for r in rows if r.is_current)
        rkey = f"{requirement_id}@v{current.version}"
        summ = next((x for x in proj.summaries if x.requirement_id == requirement_id), None)
        rtm_rows = {r.criterion_id: r for r in proj.rows if r.requirement_id == requirement_id}

        source = None
        if current.src_document and current.src_line_start:
            doc = session.scalars(select(SourceDocument).where(
                SourceDocument.project_id == project.id, SourceDocument.path == current.src_document,
                SourceDocument.is_current.is_(True))).first()
            if doc:
                lines = doc.text.splitlines()
                lo = max(1, current.src_line_start - context)
                hi = min(len(lines), (current.src_line_end or current.src_line_start) + context)
                source = s.SourcePassage(
                    document=doc.path, section=current.src_section, line_start=current.src_line_start,
                    line_end=current.src_line_end or current.src_line_start,
                    lines=[s.SourceLine(number=i, text=lines[i - 1],
                                        highlighted=current.src_line_start <= i <= (current.src_line_end or i))
                           for i in range(lo, hi + 1)])

        criteria = []
        for _, ac in sorted(store.neighbors(rkey, [m.HAS_CRITERION], "out"), key=lambda x: x[1]["criterion_id"]):
            tests = []
            for edge, t in store.neighbors(ac["key"], [m.VERIFIES], "in", ["proposed", "confirmed", "verified", "stale"]):
                execs = sorted((n for _, n in store.neighbors(t["key"], [m.EXECUTES], "in")),
                               key=lambda n: n.get("executed_at") or "", reverse=True)
                ex = execs[0] if execs else None
                tests.append(s.TestEvidence(key=t["key"], name=t["name"], file=t["file"], link=_link_info(edge),
                                            outcome=ex["outcome"] if ex else "not run",
                                            executed_at=ex.get("executed_at") if ex else None,
                                            message=ex.get("message") if ex else None))
            row = rtm_rows.get(ac["criterion_id"])
            criteria.append(s.CriterionDetail(
                criterion_id=ac["criterion_id"], text=ac["text"], kind=ac["kind"], origin=ac["origin"],
                classification=ac["classification"], review_status=ac["review_status"],
                line_start=ac.get("src_line_start"), tests=tests,
                status=row.criterion_status if row else "red",
                reasons=[r for r in (row.criterion_reasons.split(" | ") if row and row.criterion_reasons else [])]))

        tasks = []
        for edge, task in store.neighbors(rkey, [m.ADDRESSED_BY], "out", ["proposed", "confirmed", "verified", "stale"]):
            steps = []
            for _, step in store.neighbors(task["key"], [m.HAS_PLAN_STEP], "out"):
                relevant = requirement_id in (step.get("requirement_ids") or []) or \
                    (edge.get("evidence") or "").startswith(f"{step['step_id']}:")
                if not relevant:
                    continue
                files = [s.FileEvidence(path=c["path"], link=_link_info(e))
                         for e, c in store.neighbors(step["key"], [m.MODIFIES], "out")]
                steps.append(s.StepDetail(key=step["key"], step_id=step["step_id"], title=step.get("title"),
                                          completed=bool(step.get("completed")), files=files))
            tasks.append(s.TaskDetail(
                key=task["key"], task_id=task["task_id"], title=task.get("title"),
                review_outcome=task.get("review_outcome"), link=_link_info(edge),
                steps=sorted(steps, key=lambda x: x.step_id),
                files=[s.FileEvidence(path=c["path"], link=_link_info(e))
                       for e, c in store.neighbors(task["key"], [m.TOUCHES_FILE], "out")],
                artifact_paths=task.get("artifact_paths") or []))

        reviews = [s.ReviewFindingOut(key=rf["key"], finding_id=rf["finding_id"], title=rf.get("title"),
                                      severity=rf.get("severity", "medium"), resolved=bool(rf.get("resolved")),
                                      task_id=rf.get("task_id"))
                   for _, rf in store.neighbors(rkey, [m.CONCERNS], "in")]
        related = [f for f in proj.findings if requirement_id in f.artifact_ids or rkey in f.artifact_ids]
        return s.RequirementDetail(
            requirement=item, reasons=summ.reasons if summ else [], warnings=current.warnings or [],
            source=source, criteria=criteria, tasks=tasks, review_findings=reviews,
            versions=[s.VersionOut(version=r.version, statement=r.statement, review_status=r.review_status,
                                   content_hash=r.content_hash, is_current=r.is_current,
                                   created_at=r.created_at.isoformat(), change_request_id=r.change_request_id)
                      for r in sorted(rows, key=lambda r: r.version, reverse=True)],
            findings=[s.FindingOut(finding_id=f.finding_id, kind=f.kind, message=f.message,
                                   severity=f.severity.value, artifact_ids=f.artifact_ids, evidence=f.evidence,
                                   status=f.status) for f in related])

    # ---- RTM
    @app.get("/api/projects/{project_id}/rtm", response_model=list[s.RTMRowOut], tags=["assurance"])
    def rtm_json(project: Project = Depends(get_project), session: Session = Depends(get_session)):
        return [s.RTMRowOut(**asdict(r)) for r in _require_ingested(session, project).rows]

    @app.get("/api/projects/{project_id}/rtm.csv", tags=["assurance"], response_class=StreamingResponse)
    def rtm_csv(project: Project = Depends(get_project), session: Session = Depends(get_session)):
        rows = _require_ingested(session, project).rows
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=list(s.RTMRowOut.model_fields))
        w.writeheader()
        for r in rows:
            w.writerow(asdict(r))
        return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                                 headers={"Content-Disposition": f'attachment; filename="{project.id}-rtm.csv"'})

    # ---- graph
    @app.get("/api/projects/{project_id}/graph", response_model=s.GraphOut, tags=["assurance"])
    def graph(focus: str | None = None, hops: int = Query(2, ge=1, le=3), include_rejected: bool = False,
              project: Project = Depends(get_project), session: Session = Depends(get_session)):
        store = _require_ingested(session, project).store
        statuses = None if include_rejected else ["proposed", "confirmed", "verified", "stale"]
        if focus:
            req = next((n for n in m.current_requirements(store) if n["requirement_id"] == focus), None)
            if req is None:
                raise HTTPException(404, f"Requirement {focus} not found")
            # Stay on this requirement's trace: skip other requirements and their criteria, and do not
            # walk through hub nodes (the BRD every requirement cites) into unrelated parts of the graph.
            def own(node: dict) -> bool:
                return node["label"] not in ("Requirement", "AcceptanceCriterion") or node.get("requirement_id") == focus

            keys = {req["key"]} | set(within_hops(store, req["key"], hops, statuses=statuses, include=own,
                                                  expand=lambda n: n["label"] != "Source"))
            for k in list(keys):                         # attach latest executions to visible tests
                node = store.get_node(k)
                if node and node["label"] == "TestCase":
                    keys |= {n["key"] for _, n in store.neighbors(k, [m.EXECUTES], "in")}
        else:
            keys = {n["key"] for n in store.nodes() if n.get("is_current", True) is not False}
        nodes = [store.get_node(k) for k in sorted(keys)]
        edges = [e for e in store.edges() if e["src"] in keys and e["dst"] in keys
                 and (statuses is None or e.get("status") in statuses)]
        return s.GraphOut(
            nodes=[s.GraphNode(id=n["key"], label=n["label"], title=_node_title(n), subtitle=_node_subtitle(n),
                               status=_node_status(n), is_focus=bool(focus) and n.get("requirement_id") == focus
                               and n["label"] == "Requirement") for n in nodes],
            edges=[s.GraphEdge(id=f"{e['src']}|{e['rel_type']}|{e['dst']}", source=e["src"], target=e["dst"],
                               rel_type=e["rel_type"], status=e.get("status"), link_source=e.get("link_source"),
                               confidence=e.get("confidence")) for e in edges])

    # ---- links (human review)
    def _link_out(row: TraceLinkRow, store) -> s.LinkOut:
        src, dst = store.get_node(row.src_key), store.get_node(row.dst_key)
        return s.LinkOut(
            id=row.id, src_key=row.src_key, src_title=_node_title(src) if src else row.src_key,
            src_label=src["label"] if src else "?", dst_key=row.dst_key,
            dst_title=_node_title(dst) if dst else row.dst_key, dst_label=dst["label"] if dst else "?",
            rel_type=row.rel_type, status=row.status, link_source=row.link_source, confidence=row.confidence,
            evidence=row.evidence, creator=row.creator, human_decision=row.human_decision,
            decided_by=row.decided_by, active=row.active, updated_at=row.updated_at.isoformat())

    @app.get("/api/projects/{project_id}/links", response_model=list[s.LinkOut], tags=["review"])
    def list_links(status: str | None = None, rel_type: str | None = None, reviewable: bool = False,
                   project: Project = Depends(get_project), session: Session = Depends(get_session)):
        store = _require_ingested(session, project).store
        q = select(TraceLinkRow).where(TraceLinkRow.project_id == project.id, TraceLinkRow.active.is_(True))
        if status:
            q = q.where(TraceLinkRow.status == status)
        if rel_type:
            q = q.where(TraceLinkRow.rel_type == rel_type)
        if reviewable:
            q = q.where((TraceLinkRow.status.in_(["proposed"])) | TraceLinkRow.human_decision.is_not(None))
        return [_link_out(r, store) for r in session.scalars(q.order_by(TraceLinkRow.id))]

    @app.patch("/api/projects/{project_id}/links/{link_id}", response_model=s.LinkOut, tags=["review"])
    def decide_link(link_id: int, body: s.LinkDecision, project: Project = Depends(get_project),
                    session: Session = Depends(get_session)):
        row = session.get(TraceLinkRow, link_id)
        if row is None or row.project_id != project.id:
            raise HTTPException(404, f"Link {link_id} not found")
        if row.status == "verified":
            raise HTTPException(409, "Verified links are backed by deterministic evidence and cannot be "
                                     "changed by review; fix the underlying evidence instead.")
        if row.status not in LINK_REVIEWABLE:
            raise HTTPException(409, f"Links with status {row.status!r} cannot be reviewed")
        before = {"status": row.status, "human_decision": row.human_decision, "decided_by": row.decided_by}
        if body.decision == "confirm":
            row.human_decision, row.status = "confirmed", "confirmed"
        elif body.decision == "reject":
            row.human_decision, row.status = "rejected", "rejected"
        else:  # reset -> back to the machine proposal
            row.human_decision, row.status = None, "proposed"
        row.decided_by = body.actor if body.decision != "reset" else None
        row.updated_at = utcnow()
        repo_db.audit(session, project.id, body.actor, f"link-{body.decision}", "trace_link",
                      f"{row.src_key} -[{row.rel_type}]-> {row.dst_key}", before=before,
                      after={"status": row.status, "human_decision": row.human_decision}, comment=body.comment)
        session.flush()
        return _link_out(row, build_projection(session, project.id).store)

    # ---- coverage / quality / consistency
    @app.get("/api/projects/{project_id}/coverage", response_model=s.CoverageOut, tags=["assurance"])
    def coverage(project: Project = Depends(get_project), session: Session = Depends(get_session)):
        return coverage_report(_require_ingested(session, project).store).as_dict()

    @app.get("/api/projects/{project_id}/quality", response_model=list[s.QualityOut], tags=["assurance"])
    def quality_list(project: Project = Depends(get_project), session: Session = Depends(get_session)):
        _require_ingested(session, project)
        current = {(r.requirement_id, r.version): r for r in repo_db.requirement_rows(session, project.id, current_only=True)}
        rows = session.scalars(select(QualityAssessmentRow).where(QualityAssessmentRow.project_id == project.id))
        out = []
        for q in rows:
            req = current.get((q.requirement_id, q.version))
            if req is None:
                continue                       # assessments of superseded versions are kept but not listed
            out.append(s.QualityOut(requirement_id=q.requirement_id, version=q.version, statement=req.statement,
                                    score=q.score, issues=[s.QualityIssueOut(**i) for i in q.issues or []],
                                    questions=q.questions or [], suggested_rewrite=q.suggested_rewrite,
                                    sources=q.sources or [], is_current=True))
        return sorted(out, key=lambda x: (x.score, x.requirement_id))

    @app.get("/api/projects/{project_id}/consistency", response_model=s.ConsistencyOut, tags=["assurance"])
    def consistency(project: Project = Depends(get_project), session: Session = Depends(get_session)):
        _require_ingested(session, project)
        rows = session.scalars(select(FindingRow).where(
            FindingRow.project_id == project.id, FindingRow.active.is_(True),
            FindingRow.kind.in_(["contradiction", "unit-ambiguity"])).order_by(FindingRow.id)).all()
        conv = lambda r: s.FindingOut(id=r.id, finding_id=r.finding_id, kind=r.kind, message=r.message,  # noqa: E731
                                      severity=r.severity, artifact_ids=r.artifact_ids or [], evidence=r.evidence,
                                      status=r.status)
        return s.ConsistencyOut(contradictions=[conv(r) for r in rows if r.kind == "contradiction"],
                                unit_ambiguities=[conv(r) for r in rows if r.kind == "unit-ambiguity"],
                                unit_convention="1 MB = 1,048,576 bytes (binary). Sizes matching only the decimal "
                                                "reading (1,000,000 bytes) are reported as unit ambiguities.")

    # ---- findings / audit
    @app.get("/api/projects/{project_id}/findings", response_model=list[s.FindingOut], tags=["assurance"])
    def list_findings(project: Project = Depends(get_project), session: Session = Depends(get_session)):
        rows = session.scalars(select(FindingRow).where(FindingRow.project_id == project.id,
                                                        FindingRow.active.is_(True)).order_by(FindingRow.id))
        return [s.FindingOut(id=r.id, finding_id=r.finding_id, kind=r.kind, message=r.message, severity=r.severity,
                             artifact_ids=r.artifact_ids or [], evidence=r.evidence, status=r.status) for r in rows]

    @app.get("/api/projects/{project_id}/audit", response_model=list[s.AuditOut], tags=["review"])
    def audit_log(limit: int = Query(200, ge=1, le=1000), project: Project = Depends(get_project),
                  session: Session = Depends(get_session)):
        rows = session.scalars(select(AuditLog).where(AuditLog.project_id == project.id)
                               .order_by(AuditLog.id.desc()).limit(limit))
        return [s.AuditOut(id=r.id, at=r.at.isoformat(), actor=r.actor, action=r.action, target_type=r.target_type,
                           target_key=r.target_key, before=r.before, after=r.after, comment=r.comment) for r in rows]


app = create_app()


def openapi_json(path: Path) -> Path:
    import json

    path.write_text(json.dumps(create_app(seed=False).openapi(), indent=2), encoding="utf-8")
    return path
