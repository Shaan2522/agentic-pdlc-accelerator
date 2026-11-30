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
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.orm import Session

from hve_assurance import __version__
from hve_assurance.api import schemas as s
from hve_assurance.api.service import (
    ChangeRequestConflict,
    PathNotAllowed,
    apply_change_request_db,
    available_change_requests,
    edit_requirement_db,
    Projection,
    build_projection,
    ensure_default_project,
    run_ingestion,
    safe_path,
)
from hve_assurance.config import REPO_ROOT, load_settings
from hve_assurance.db import repository as repo_db
from hve_assurance.assurance.approvals import approval_state
from hve_assurance.assurance.coverage import coverage_report
from hve_assurance.assurance.versioning import ChangeRequestError
from hve_assurance.db.models import ApprovalRow, ChangePackageRow, ChangeRequestRow, ImpactItemRow, RequirementVersionRow
from hve_assurance.db.models import AgentProposalRow, AgentRunRow, HandoffRow
from hve_assurance.api import handoff_service as handoffs
from hve_assurance.api.jobs import ProjectBusy, ProjectJobs
from hve_assurance.db.models import AuditLog, FindingRow, Project, QualityAssessmentRow, Run, SourceDocument, TraceLinkRow
from hve_assurance.db.session import Database, describe, ping
from hve_assurance.agents.trace_investigator import link_key
from hve_assurance.graph import mapping as m
from hve_assurance.graph.store import within_hops
from hve_assurance.graph.sync import GraphSync
from hve_assurance.models import utcnow

log = logging.getLogger("hve_assurance.api")
WEB_DIST = REPO_ROOT / "web" / "dist"
LINK_REVIEWABLE = {"proposed", "confirmed", "rejected"}


def create_app(database: Database | None = None, auto_migrate: bool = True, seed: bool = True,
               graph_backend: str | None = None) -> FastAPI:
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
        app.state.graph = GraphSync(backend=graph_backend)
        if app.state.graph.enabled:
            with db.session() as session:
                for project in session.scalars(select(Project)):
                    if repo_db.latest_run(session, project.id):
                        app.state.graph.sync(session, project.id)
        info = describe(db.engine)
        if info["fallback"]:
            log.warning("Running on the SQLite fallback database (%s); PostgreSQL is the target.", info["database"])
        yield
        app.state.graph.close()
        db.engine.dispose()

    app = FastAPI(title="HVE Assurance API", version=__version__, lifespan=lifespan,
                  description="Requirement traceability and change-impact intelligence for Microsoft HVE Core. "
                              "AI proposes, deterministic evidence verifies, humans approve.")
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                       allow_methods=["*"], allow_headers=["*"])
    app.state.jobs = ProjectJobs()

    @app.exception_handler(ProjectBusy)
    async def _busy(_request: Request, exc: ProjectBusy):
        return JSONResponse(status_code=409, content={"detail": str(exc)})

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


# scope="function": commit BEFORE the response is sent. With the default ("request") the commit ran after the
# response, so a request sent right after a write (the UI refetching after a mutation) could miss that write.
SessionDep = Depends(get_session, scope="function")


def get_project(project_id: str, session: Session = SessionDep) -> Project:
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
        graph: GraphSync = request.app.state.graph
        graph_ok = graph.ping()
        return s.Health(status="ok" if ok and graph_ok else "degraded", database_backend=info["backend"], database_ok=ok,
                        database_fallback=info["fallback"], llm_provider=settings.llm_provider,
                        available_providers=settings.available_providers(),
                        graph_backend=graph.backend, graph_ok=graph_ok, graph_error=graph.last_error,
                        version=__version__)

    # ---- projects / runs
    @app.get("/api/projects", response_model=list[s.ProjectOut], tags=["projects"])
    def list_projects(session: Session = SessionDep):
        return [s.ProjectOut(id=p.id, name=p.name, dataset_path=p.dataset_path, repo_path=p.repo_path,
                             last_run=_run_out(repo_db.latest_run(session, p.id)))
                for p in session.scalars(select(Project).order_by(Project.id))]

    @app.post("/api/projects", response_model=s.ProjectOut, status_code=201, tags=["projects"])
    def create_project(body: s.ProjectCreate, session: Session = SessionDep):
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
    def ingest(request: Request, body: s.IngestRequest | None = None, project: Project = Depends(get_project),
               session: Session = SessionDep):
        try:
            with request.app.state.jobs.guard(project.id, "ingestion"):
                run = run_ingestion(session, project, body.provider if body else None)
                session.commit()
            request.app.state.graph.sync(session, project.id)
        except (PathNotAllowed, FileNotFoundError, ValueError) as exc:
            raise HTTPException(422, str(exc)) from exc
        except NotImplementedError as exc:
            raise HTTPException(501, str(exc)) from exc
        return _run_out(run)

    @app.get("/api/projects/{project_id}/runs", response_model=list[s.RunOut], tags=["projects"])
    def list_runs(project: Project = Depends(get_project), session: Session = SessionDep):
        runs = session.scalars(select(Run).where(Run.project_id == project.id).order_by(Run.id.desc()))
        return [_run_out(r) for r in runs]

    # ---- agents
    @app.get("/api/projects/{project_id}/agent-runs", response_model=list[s.AgentRunOut], tags=["agents"])
    def list_agent_runs(project: Project = Depends(get_project), session: Session = SessionDep):
        rows = session.scalars(select(AgentRunRow).where(AgentRunRow.project_id == project.id)
                               .order_by(AgentRunRow.started_at.desc()))
        return [_agent_out(r) for r in rows]

    @app.get("/api/projects/{project_id}/agent-runs/{agent_run_id}", response_model=s.AgentRunDetail, tags=["agents"])
    def get_agent_run(agent_run_id: str, project: Project = Depends(get_project), session: Session = SessionDep):
        row = session.get(AgentRunRow, agent_run_id)
        if row is None or row.project_id != project.id:
            raise HTTPException(404, "agent run not found")
        return s.AgentRunDetail(**_agent_out(row).model_dump(), steps=[s.AgentStepOut(**st) for st in row.steps],
                                output=row.output)

    # ---- dashboard
    @app.get("/api/projects/{project_id}/dashboard", response_model=s.Dashboard, tags=["assurance"])
    def dashboard(project: Project = Depends(get_project), session: Session = SessionDep):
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
        current_hash = {r["requirement_id"]: r.get("content_hash") for r in reqs}
        approvals = [_approval_out(a, current_hash.get(a.artifact_id)) for a in repo_db.approvals_for(session, project.id)]
        crs = session.scalars(select(ChangeRequestRow).where(ChangeRequestRow.project_id == project.id)).all()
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
            quality_flagged=sum(1 for x in scores if x < 85),
            approvals_valid=sum(1 for a in approvals if a.state == "approved"),
            approvals_stale=sum(1 for a in approvals if a.state == "stale"),
            change_requests=len(crs),
            impact_open=sum(1 for i in session.scalars(select(ImpactItemRow).where(
                ImpactItemRow.project_id == project.id, ImpactItemRow.status == "proposed"))))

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
    def list_requirements(project: Project = Depends(get_project), session: Session = SessionDep):
        return _list_items(session, project, _require_ingested(session, project))

    @app.get("/api/projects/{project_id}/requirements/{requirement_id}", response_model=s.RequirementDetail,
             tags=["assurance"])
    def requirement_detail(requirement_id: str, context: int = Query(3, ge=0, le=20),
                           project: Project = Depends(get_project), session: Session = SessionDep):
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
                line_start=ac.get("src_line_start"), document=ac.get("src_document") or None, tests=tests,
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
            approvals=[_approval_out(a, current.content_hash) for a in repo_db.approvals_for(session, project.id, requirement_id)],
            requirement=item, reasons=summ.reasons if summ else [], warnings=current.warnings or [],
            source=source, criteria=criteria, tasks=tasks, review_findings=reviews,
            versions=[s.VersionOut(version=r.version, statement=r.statement, review_status=r.review_status,
                                   content_hash=r.content_hash, is_current=r.is_current,
                                   created_at=r.created_at.isoformat(), change_request_id=r.change_request_id,
                                   source_document=r.src_document)
                      for r in sorted(rows, key=lambda r: r.version, reverse=True)],
            findings=[s.FindingOut(finding_id=f.finding_id, kind=f.kind, message=f.message,
                                   severity=f.severity.value, artifact_ids=f.artifact_ids, evidence=f.evidence,
                                   status=f.status) for f in related])

    # ---- RTM
    @app.get("/api/projects/{project_id}/rtm", response_model=list[s.RTMRowOut], tags=["assurance"])
    def rtm_json(project: Project = Depends(get_project), session: Session = SessionDep):
        return [s.RTMRowOut(**asdict(r)) for r in _require_ingested(session, project).rows]

    @app.get("/api/projects/{project_id}/rtm.csv", tags=["assurance"], response_class=StreamingResponse)
    def rtm_csv(project: Project = Depends(get_project), session: Session = SessionDep):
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
    def graph(request: Request, focus: str | None = None, hops: int = Query(2, ge=1, le=3),
              include_rejected: bool = False, project: Project = Depends(get_project),
              session: Session = SessionDep):
        _require_ingested(session, project)
        store = request.app.state.graph.reader(project.id) or build_projection(session, project.id).store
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
            nodes=[s.GraphNode(id=n["key"], label=n["label"], title=m.node_title(n), subtitle=_node_subtitle(n),
                               status=_node_status(n), is_focus=bool(focus) and n.get("requirement_id") == focus
                               and n["label"] == "Requirement") for n in nodes],
            edges=[s.GraphEdge(id=f"{e['src']}|{e['rel_type']}|{e['dst']}", source=e["src"], target=e["dst"],
                               rel_type=e["rel_type"], status=e.get("status"), link_source=e.get("link_source"),
                               confidence=e.get("confidence")) for e in edges])

    # ---- links (human review)
    def _assessments(session: Session, project_id: str) -> dict[str, AgentProposalRow]:
        return {r.subject_key: r for r in session.scalars(select(AgentProposalRow).where(
            AgentProposalRow.project_id == project_id, AgentProposalRow.kind == "link-assessment",
            AgentProposalRow.active.is_(True)))}

    def _link_out(row: TraceLinkRow, store, assessments: dict[str, AgentProposalRow] | None = None) -> s.LinkOut:
        src, dst = store.get_node(row.src_key), store.get_node(row.dst_key)
        a = (assessments or {}).get(link_key(row.src_key, row.rel_type, row.dst_key))
        return s.LinkOut(
            id=row.id, src_key=row.src_key, src_title=m.node_title(src) if src else row.src_key,
            src_label=src["label"] if src else "?", dst_key=row.dst_key,
            dst_title=m.node_title(dst) if dst else row.dst_key, dst_label=dst["label"] if dst else "?",
            rel_type=row.rel_type, status=row.status, link_source=row.link_source, confidence=row.confidence,
            evidence=row.evidence, creator=row.creator, human_decision=row.human_decision,
            decided_by=row.decided_by, active=row.active, updated_at=row.updated_at.isoformat(),
            stale_reason=row.stale_reason,
            agent_assessment=s.LinkAssessmentInfo(proposal_id=a.id, verdict=a.verdict, verified=a.verified,
                                                  rationale=a.payload.get("rationale", "")) if a else None)

    @app.get("/api/projects/{project_id}/links", response_model=list[s.LinkOut], tags=["review"])
    def list_links(status: str | None = None, rel_type: str | None = None, reviewable: bool = False,
                   project: Project = Depends(get_project), session: Session = SessionDep):
        store = _require_ingested(session, project).store
        q = select(TraceLinkRow).where(TraceLinkRow.project_id == project.id, TraceLinkRow.active.is_(True))
        if status:
            q = q.where(TraceLinkRow.status == status)
        if rel_type:
            q = q.where(TraceLinkRow.rel_type == rel_type)
        if reviewable:
            q = q.where((TraceLinkRow.status.in_(["proposed", "stale"])) | TraceLinkRow.human_decision.is_not(None))
        assessments = _assessments(session, project.id)
        return [_link_out(r, store, assessments) for r in session.scalars(q.order_by(TraceLinkRow.id))]

    @app.patch("/api/projects/{project_id}/links/{link_id}", response_model=s.LinkOut, tags=["review"])
    def decide_link(link_id: int, body: s.LinkDecision, request: Request, project: Project = Depends(get_project),
                    session: Session = SessionDep):
        row = session.get(TraceLinkRow, link_id)
        if row is None or row.project_id != project.id:
            raise HTTPException(404, f"Link {link_id} not found")
        if row.status == "verified":
            raise HTTPException(409, "Verified links are backed by deterministic evidence and cannot be "
                                     "changed by review; fix the underlying evidence instead.")
        if row.stale_reason and body.decision == "confirm":
            raise HTTPException(409, "A stale link clears only when its evidence changes. If it no longer applies "
                                     "(for example a task superseded by newer work), reject it.")
        if row.status not in LINK_REVIEWABLE | {"stale"}:
            raise HTTPException(409, f"Links with status {row.status!r} cannot be reviewed")
        before = {"status": row.status, "human_decision": row.human_decision, "decided_by": row.decided_by}
        if body.decision == "confirm":
            row.human_decision, row.status = "confirmed", "confirmed"
        elif body.decision == "reject":
            row.human_decision, row.status = "rejected", "rejected"
        else:  # reset -> back to the machine proposal (a link that went stale returns to stale)
            row.human_decision, row.status = None, "stale" if row.stale_reason else "proposed"
        row.decided_by = body.actor if body.decision != "reset" else None
        row.updated_at = utcnow()
        repo_db.audit(session, project.id, body.actor, f"link-{body.decision}", "trace_link",
                      f"{row.src_key} -[{row.rel_type}]-> {row.dst_key}", before=before,
                      after={"status": row.status, "human_decision": row.human_decision}, comment=body.comment)
        session.flush()
        request.app.state.graph.sync(session, project.id)
        return _link_out(row, build_projection(session, project.id).store, _assessments(session, project.id))

    # ---- agent proposals (human review of what agents propose)
    def _proposal_out(session: Session, r: AgentProposalRow) -> s.AgentProposalOut:
        pl = r.payload or {}
        link = None
        if r.kind == "link-assessment" and pl.get("link"):
            ln = pl["link"]
            link = session.scalars(select(TraceLinkRow).where(
                TraceLinkRow.project_id == r.project_id, TraceLinkRow.src_key == ln["src_key"],
                TraceLinkRow.rel_type == ln["rel_type"], TraceLinkRow.dst_key == ln["dst_key"])).first()
        return s.AgentProposalOut(
            id=r.id, agent=r.agent, agent_run_id=r.agent_run_id, kind=r.kind, subject_key=r.subject_key,
            title=r.title, verdict=r.verdict, verified=r.verified, rationale=pl.get("rationale", ""),
            evidence=[s.AgentCitation(**e) for e in pl.get("evidence", [])],
            checks=[s.StubCheck(**c) for c in pl.get("checks", [])], code=pl.get("code"), file=pl.get("file"),
            criterion_id=pl.get("criterion_id"), requirement_id=pl.get("requirement_id"),
            criterion_text=pl.get("criterion_text"), implementation_found=pl.get("implementation_found"),
            link_id=link.id if link else None, link_status=link.status if link else None, status=r.status,
            decided_by=r.decided_by, decided_at=r.decided_at.isoformat() if r.decided_at else None, active=r.active,
            updated_at=r.updated_at.isoformat())

    def _get_proposal(session: Session, project: Project, proposal_id: int) -> AgentProposalRow:
        row = session.get(AgentProposalRow, proposal_id)
        if row is None or row.project_id != project.id:
            raise HTTPException(404, f"Proposal {proposal_id} not found")
        return row

    @app.get("/api/projects/{project_id}/agent-proposals", response_model=list[s.AgentProposalOut], tags=["agents"])
    def list_proposals(kind: str | None = None, include_inactive: bool = False,
                       project: Project = Depends(get_project), session: Session = SessionDep):
        q = select(AgentProposalRow).where(AgentProposalRow.project_id == project.id)
        if kind:
            q = q.where(AgentProposalRow.kind == kind)
        if not include_inactive:
            q = q.where(AgentProposalRow.active.is_(True))
        return [_proposal_out(session, r) for r in session.scalars(q.order_by(AgentProposalRow.kind,
                                                                               AgentProposalRow.subject_key))]

    @app.patch("/api/projects/{project_id}/agent-proposals/{proposal_id}", response_model=s.AgentProposalOut,
               tags=["agents"])
    def decide_proposal(proposal_id: int, body: s.ProposalDecision, project: Project = Depends(get_project),
                        session: Session = SessionDep):
        row = _get_proposal(session, project, proposal_id)
        if row.kind == "link-assessment":
            raise HTTPException(409, "A link assessment is advisory: confirm or reject the link itself in Link review.")
        before = {"status": row.status, "decided_by": row.decided_by}
        row.status = {"accept": "accepted", "dismiss": "dismissed", "reset": "proposed"}[body.decision]
        row.decided_by = body.actor if body.decision != "reset" else None
        row.decided_at = utcnow() if body.decision != "reset" else None
        repo_db.audit(session, project.id, body.actor, f"proposal-{body.decision}", "agent_proposal",
                      f"{row.kind}:{row.subject_key}", before=before,
                      after={"status": row.status, "decided_by": row.decided_by}, comment=body.comment)
        session.flush()
        return _proposal_out(session, row)

    @app.get("/api/projects/{project_id}/agent-proposals/{proposal_id}/draft.py", tags=["agents"],
             response_class=PlainTextResponse)
    def proposal_draft(proposal_id: int, project: Project = Depends(get_project), session: Session = SessionDep):
        row = _get_proposal(session, project, proposal_id)
        code = (row.payload or {}).get("code")
        if row.kind != "test-stub" or not code:
            raise HTTPException(404, "This proposal has no draft test")
        name = Path((row.payload or {}).get("file") or "test_draft.py").name
        header = (f"# Draft test proposed by the {row.agent} agent (run {row.agent_run_id}); status: {row.status}.\n"
                  "# Not part of the repository until a developer adds it through an HVE task.\n")
        return PlainTextResponse(header + code, media_type="text/x-python",
                                 headers={"Content-Disposition": f'attachment; filename="{name}"'})

    # ---- coverage / quality / consistency
    @app.get("/api/projects/{project_id}/coverage", response_model=s.CoverageOut, tags=["assurance"])
    def coverage(project: Project = Depends(get_project), session: Session = SessionDep):
        return coverage_report(_require_ingested(session, project).store).as_dict()

    @app.get("/api/projects/{project_id}/quality", response_model=list[s.QualityOut], tags=["assurance"])
    def quality_list(project: Project = Depends(get_project), session: Session = SessionDep):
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
    def consistency(project: Project = Depends(get_project), session: Session = SessionDep):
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

    # ---- human edit -> new version through the change-request path
    @app.post("/api/projects/{project_id}/requirements/{requirement_id}/edits", response_model=s.ChangeRequestDetail,
              status_code=201, tags=["governance"])
    def edit_requirement(requirement_id: str, body: s.RequirementEdit, request: Request,
                         project: Project = Depends(get_project), session: Session = SessionDep):
        current = session.scalars(select(RequirementVersionRow).where(
            RequirementVersionRow.project_id == project.id, RequirementVersionRow.requirement_id == requirement_id,
            RequirementVersionRow.is_current.is_(True))).first()
        if current is None:
            raise HTTPException(404, f"Requirement {requirement_id} not found")
        if body.version != current.version:
            raise HTTPException(409, f"{requirement_id} is now v{current.version}; you edited v{body.version}.")
        same_text = " ".join(body.statement.split()) == " ".join(current.statement.split())
        texts = {c.criterion_id: c.text for c in current.criteria}
        same_criteria = all(texts.get(k) == (None if v is None else " ".join(v.split())) for k, v in body.criteria.items())
        if same_text and same_criteria:
            raise HTTPException(422, "Nothing changed")
        try:
            with request.app.state.jobs.guard(project.id, "change-request", requirement_id, body.actor):
                row = edit_requirement_db(session, project, requirement_id, body.statement, body.criteria, body.reason,
                                          body.actor)
                session.commit()
        except ChangeRequestConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except (ChangeRequestError, ValueError) as exc:
            raise HTTPException(422, str(exc)) from exc
        request.app.state.graph.sync(session, project.id)
        return _cr_detail(session, project, row)

    # ---- approvals (human only; bound to version + content hash)
    @app.post("/api/projects/{project_id}/requirements/{requirement_id}/approvals", response_model=s.ApprovalOut,
              status_code=201, tags=["governance"])
    def approve(requirement_id: str, body: s.ApprovalIn, request: Request, project: Project = Depends(get_project),
                session: Session = SessionDep):
        row = session.scalars(select(RequirementVersionRow).where(
            RequirementVersionRow.project_id == project.id, RequirementVersionRow.requirement_id == requirement_id,
            RequirementVersionRow.is_current.is_(True))).first()
        if row is None:
            raise HTTPException(404, f"Requirement {requirement_id} not found")
        if body.version is not None and body.version != row.version:
            raise HTTPException(409, f"{requirement_id} is now v{row.version}; you reviewed v{body.version}. Reload and review again.")
        decision = "approved" if body.decision == "approve" else "rejected"
        a = repo_db.record_approval(session, project.id, row, body.actor, body.role, decision, body.comment)
        request.app.state.graph.sync(session, project.id)
        return _approval_out(a, row.content_hash)

    @app.get("/api/projects/{project_id}/approvals", response_model=list[s.ApprovalOut], tags=["governance"])
    def list_approvals(project: Project = Depends(get_project), session: Session = SessionDep):
        current = {r.requirement_id: r.content_hash for r in repo_db.requirement_rows(session, project.id, current_only=True)}
        return [_approval_out(a, current.get(a.artifact_id)) for a in reversed(repo_db.approvals_for(session, project.id))]

    # ---- change requests, impact and HVE change packages
    @app.get("/api/projects/{project_id}/change-requests/available", response_model=list[s.AvailableChangeRequest],
             tags=["change"])
    def change_requests_available(project: Project = Depends(get_project), session: Session = SessionDep):
        return available_change_requests(session, project)

    @app.get("/api/projects/{project_id}/change-requests", response_model=list[s.ChangeRequestOut], tags=["change"])
    def change_requests(project: Project = Depends(get_project), session: Session = SessionDep):
        rows = session.scalars(select(ChangeRequestRow).where(ChangeRequestRow.project_id == project.id)
                               .order_by(ChangeRequestRow.id.desc()))
        return [_cr_out(session, r) for r in rows]

    @app.post("/api/projects/{project_id}/change-requests", response_model=s.ChangeRequestDetail, status_code=201,
              tags=["change"])
    def apply_cr(body: s.ApplyChangeRequest, request: Request, project: Project = Depends(get_project),
                 session: Session = SessionDep):
        try:
            with request.app.state.jobs.guard(project.id, "change-request", body.path, body.actor):
                row = apply_change_request_db(session, project, body.path, body.actor, body.provider)
                session.commit()
        except ChangeRequestConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except (PathNotAllowed, ChangeRequestError, ValueError, KeyError) as exc:
            raise HTTPException(422, str(exc)) from exc
        request.app.state.graph.sync(session, project.id)
        return _cr_detail(session, project, row)

    def _get_cr(session: Session, project: Project, cr_id: str) -> ChangeRequestRow:
        row = session.scalars(select(ChangeRequestRow).where(ChangeRequestRow.project_id == project.id,
                                                             ChangeRequestRow.cr_id == cr_id)).first()
        if row is None:
            raise HTTPException(404, f"Change request {cr_id} not found")
        return row

    @app.get("/api/projects/{project_id}/change-requests/{cr_id}", response_model=s.ChangeRequestDetail,
             tags=["change"])
    def change_request_detail(cr_id: str, project: Project = Depends(get_project),
                              session: Session = SessionDep):
        return _cr_detail(session, project, _get_cr(session, project, cr_id))

    @app.patch("/api/projects/{project_id}/change-requests/{cr_id}/impact/{item_id}", response_model=s.ImpactItemOut,
               tags=["change"])
    def decide_impact(cr_id: str, item_id: int, body: s.ImpactDecision, project: Project = Depends(get_project),
                      session: Session = SessionDep):
        cr = _get_cr(session, project, cr_id)
        item = session.get(ImpactItemRow, item_id)
        if item is None or item.change_request_id != cr.id:
            raise HTTPException(404, f"Impact item {item_id} not found")
        before = {"status": item.status, "decided_by": item.decided_by}
        item.status = {"confirm": "confirmed", "not-affected": "not-affected", "reset": "proposed"}[body.decision]
        item.decided_by = None if body.decision == "reset" else body.actor
        item.decided_at = None if body.decision == "reset" else utcnow()
        repo_db.audit(session, project.id, body.actor, f"impact-{body.decision}", "impact_item",
                      f"{cr_id}: {item.title}", before=before, after={"status": item.status}, comment=body.comment)
        session.flush()
        return _impact_out(item)

    @app.get("/api/projects/{project_id}/change-requests/{cr_id}/package", tags=["change"])
    def package_json(cr_id: str, project: Project = Depends(get_project), session: Session = SessionDep):
        pkg = _package(session, _get_cr(session, project, cr_id))
        return JSONResponse(pkg.payload, headers={"Content-Disposition": f'attachment; filename="{cr_id}-package.json"'})

    @app.get("/api/projects/{project_id}/change-requests/{cr_id}/package.md", tags=["change"],
             response_class=PlainTextResponse)
    def package_markdown(cr_id: str, project: Project = Depends(get_project), session: Session = SessionDep):
        pkg = _package(session, _get_cr(session, project, cr_id))
        return PlainTextResponse(pkg.markdown, media_type="text/markdown",
                                 headers={"Content-Disposition": f'attachment; filename="{cr_id}-package.md"'})

    # ---- HVE orchestration: hand the package to HVE Core, follow its RPI work, check closure
    @app.get("/api/projects/{project_id}/handoffs", response_model=list[s.HandoffOut], tags=["orchestration"])
    def list_handoffs(request: Request, project: Project = Depends(get_project), session: Session = SessionDep):
        rows = session.scalars(select(HandoffRow).where(HandoffRow.project_id == project.id).order_by(HandoffRow.id.desc()))
        return [_handoff_out(session.get(ChangeRequestRow, h.change_request_id), h, request.app.state.jobs) for h in rows]

    @app.get("/api/projects/{project_id}/change-requests/{cr_id}/handoff", response_model=s.HandoffOut | None,
             tags=["orchestration"])
    def get_handoff(cr_id: str, request: Request, project: Project = Depends(get_project),
                    session: Session = SessionDep):
        cr = _get_cr(session, project, cr_id)
        h = handoffs.get_handoff(session, project, cr)
        return _handoff_out(cr, h, request.app.state.jobs) if h else None

    @app.post("/api/projects/{project_id}/change-requests/{cr_id}/handoff", response_model=s.HandoffOut,
              status_code=201, tags=["orchestration"])
    def create_handoff(cr_id: str, body: s.HandoffIn, request: Request, project: Project = Depends(get_project),
                       session: Session = SessionDep):
        cr = _get_cr(session, project, cr_id)
        try:
            with request.app.state.jobs.guard(project.id, "change-request", cr_id, body.actor):
                h = handoffs.hand_off(session, project, cr, body.actor)
                session.commit()
        except ChangeRequestConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except (PathNotAllowed, OSError) as exc:
            raise HTTPException(422, str(exc)) from exc
        return _handoff_out(cr, h, request.app.state.jobs)

    @app.post("/api/projects/{project_id}/change-requests/{cr_id}/handoff/check", response_model=s.HandoffOut,
              status_code=202, tags=["orchestration"])
    def closure_check(cr_id: str, body: s.ClosureCheckIn, request: Request, project: Project = Depends(get_project),
                      session: Session = SessionDep):
        """Start the closure check in the background and return at once (``check_running``: true).

        It re-ingests with the project's AI provider, which can take many minutes; poll the handoff until
        ``check_running`` is false, then read ``verdict`` and ``checks`` (or ``check_error``)."""
        cr = _get_cr(session, project, cr_id)
        h = handoffs.get_handoff(session, project, cr)
        if h is None:
            raise HTTPException(409, f"{cr_id} has not been handed off to HVE Core yet")
        jobs: ProjectJobs = request.app.state.jobs
        job = jobs.acquire(project.id, "closure-check", cr_id, body.actor)   # ProjectBusy -> 409
        db, graph = request.app.state.db, request.app.state.graph
        project_id, actor, provider = project.id, body.actor, body.provider

        def work() -> None:
            with db.session() as bg:
                p = bg.get(Project, project_id)
                c = _get_cr(bg, p, cr_id)
                handoffs.check_closure(bg, p, c, handoffs.get_handoff(bg, p, c), actor, provider)
                bg.commit()
                graph.sync(bg, project_id)

        jobs.start(job, work, public_errors=(ChangeRequestConflict, PathNotAllowed, FileNotFoundError, ValueError))
        return _handoff_out(cr, h, jobs)

    # ---- evaluation (step 15: development and held-out datasets)
    @app.get("/api/evaluation", response_model=list[s.EvaluationDatasetOut], tags=["evaluation"])
    def evaluation_overview():
        from hve_assurance import evaluation as ev

        return [_dataset_out(d, ev.first_runs(d["name"]), ev.latest_results(d["name"])) for d in ev.list_datasets()]

    @app.post("/api/evaluation/runs", response_model=s.EvaluationDatasetOut, status_code=201, tags=["evaluation"])
    def run_evaluation(body: s.EvaluationRunIn):
        """Run the deterministic offline evaluation (about a second). LLM providers run from the CLI only."""
        from datetime import datetime, timezone

        from hve_assurance import evaluation as ev

        d = next((x for x in ev.list_datasets() if x["name"] == body.dataset), None)
        if d is None:
            raise HTTPException(404, f"Dataset {body.dataset} not found")
        try:
            result = ev.evaluate(d["path"], "offline")
        except (FileNotFoundError, ValueError, KeyError) as exc:
            raise HTTPException(422, f"Evaluation failed: {exc}") from exc
        result["evaluated_at"] = datetime.now(timezone.utc).isoformat()
        ev.save_result(result)
        return _dataset_out(d, ev.first_runs(d["name"]), ev.latest_results(d["name"]))

    # ---- findings / audit
    @app.get("/api/projects/{project_id}/findings", response_model=list[s.FindingOut], tags=["assurance"])
    def list_findings(project: Project = Depends(get_project), session: Session = SessionDep):
        rows = session.scalars(select(FindingRow).where(FindingRow.project_id == project.id,
                                                        FindingRow.active.is_(True)).order_by(FindingRow.id))
        return [s.FindingOut(id=r.id, finding_id=r.finding_id, kind=r.kind, message=r.message, severity=r.severity,
                             artifact_ids=r.artifact_ids or [], evidence=r.evidence, status=r.status) for r in rows]

    @app.patch("/api/projects/{project_id}/findings/{finding_row_id}", response_model=s.FindingOut, tags=["review"])
    def decide_finding(finding_row_id: int, body: s.FindingDecision, request: Request,
                       project: Project = Depends(get_project), session: Session = SessionDep):
        from hve_assurance.db.models import FindingRow as _FindingRow

        row = session.get(_FindingRow, finding_row_id)
        if row is None or row.project_id != project.id:
            raise HTTPException(404, f"Finding {finding_row_id} not found")
        before = {"status": row.status}
        row.status = body.status
        repo_db.audit(session, project.id, body.actor, f"finding-{body.status}", "finding", row.finding_id,
                      before=before, after={"status": row.status}, comment=body.comment)
        session.flush()
        request.app.state.graph.sync(session, project.id)
        return s.FindingOut(id=row.id, finding_id=row.finding_id, kind=row.kind, message=row.message,
                            severity=row.severity, artifact_ids=row.artifact_ids or [], evidence=row.evidence,
                            status=row.status)

    @app.get("/api/projects/{project_id}/audit", response_model=list[s.AuditOut], tags=["review"])
    def audit_log(limit: int = Query(200, ge=1, le=1000), project: Project = Depends(get_project),
                  session: Session = SessionDep):
        rows = session.scalars(select(AuditLog).where(AuditLog.project_id == project.id)
                               .order_by(AuditLog.id.desc()).limit(limit))
        return [s.AuditOut(id=r.id, at=r.at.isoformat(), actor=r.actor, action=r.action, target_type=r.target_type,
                           target_key=r.target_key, before=r.before, after=r.after, comment=r.comment) for r in rows]


def _result_out(r: dict) -> s.EvaluationResultOut:
    from hve_assurance.evaluation import metric_rows

    imp = r.get("metrics", {}).get("impact", {})
    return s.EvaluationResultOut(provider=r["provider"], model=r.get("model"), evaluated_at=r.get("evaluated_at"),
                                 all_targets_met=bool(r.get("all_targets_met")),
                                 ground_truth_sha256=r.get("ground_truth_sha256"),
                                 rows=[s.MetricRow(**row) for row in metric_rows(r)],
                                 impact_missed=imp.get("missed", []), impact_unexpected=imp.get("unexpected", []),
                                 llm_calls=r.get("llm_calls", 0), llm_warnings=len(r.get("llm_warnings", [])))


def _dataset_out(d: dict, first: list[dict], latest: list[dict]) -> s.EvaluationDatasetOut:
    return s.EvaluationDatasetOut(name=d["name"], held_out=d["held_out"], frozen=d["frozen"],
                                  ground_truth_sha256=d["ground_truth_sha256"], notes=d["notes"],
                                  first_runs=[_result_out(r) for r in first], latest=[_result_out(r) for r in latest])


def _agent_out(r: AgentRunRow) -> s.AgentRunOut:
    out, m = r.output or {}, r.metrics or {}
    return s.AgentRunOut(id=r.id, run_id=r.run_id, agent=r.agent, subject=r.subject, goal=r.goal, brain=r.brain,
                         status=r.status, started_at=r.started_at.isoformat(),
                         finished_at=r.finished_at.isoformat() if r.finished_at else None,
                         tool_calls=m.get("tool_calls", 0), llm_calls=m.get("llm_calls", 0),
                         cache_hits=m.get("cache_hits", 0), tokens=m.get("tokens", 0),
                         added=list(out.get("added", [])), notes=out.get("notes"), error=r.error,
                         summary={k: int(v) for k, v in (out.get("summary") or {}).items()})


def _approval_out(a: ApprovalRow, current_hash: str | None) -> s.ApprovalOut:
    return s.ApprovalOut(id=a.id, requirement_id=a.artifact_id, version=a.artifact_version, approver=a.approver,
                         role=a.role, decision=a.decision, state=approval_state(a.decision, a.approved_hash, current_hash).value,
                         approved_hash=a.approved_hash, decided_at=a.decided_at.isoformat(), comment=a.comment)


def _impact_out(i: ImpactItemRow) -> s.ImpactItemOut:
    return s.ImpactItemOut(id=i.id, artifact_key=i.artifact_key, label=i.label, title=i.title, category=i.category,
                           confidence=i.confidence, rank=i.rank, evidence=i.evidence or [], paths=i.paths or [],
                           recommended_action=i.recommended_action, reviewer=i.reviewer, explanation=i.explanation,
                           explanation_source=i.explanation_source, status=i.status, decided_by=i.decided_by,
                           origin=i.origin or "deterministic")


def _items(session: Session, cr: ChangeRequestRow) -> list[ImpactItemRow]:
    return list(session.scalars(select(ImpactItemRow).where(ImpactItemRow.change_request_id == cr.id)
                                .order_by(ImpactItemRow.rank)))


def _cr_out(session: Session, r: ChangeRequestRow, items: list[ImpactItemRow] | None = None) -> s.ChangeRequestOut:
    items = items if items is not None else _items(session, r)
    return s.ChangeRequestOut(
        id=r.id, cr_id=r.cr_id, requirement_id=r.requirement_id, from_version=r.from_version, to_version=r.to_version,
        document_path=r.document_path, applied_by=r.applied_by, applied_at=r.applied_at.isoformat(),
        provider=r.provider, impact_summary=r.impact_summary,
        counts=dict(Counter(i.category for i in items)), decided=sum(1 for i in items if i.status != "proposed"))


def _handoff_out(cr: ChangeRequestRow, h: HandoffRow, jobs: ProjectJobs | None = None) -> s.HandoffOut:
    job = jobs.running(h.project_id) if jobs else None
    checking = job is not None and job.kind == "closure-check" and job.subject == cr.cr_id
    return s.HandoffOut(
        check_running=checking, check_started_at=job.started_at.isoformat() if checking else None,
        check_started_by=job.actor if checking else None,
        check_error=None if checking or jobs is None else jobs.last_error(h.project_id, cr.cr_id),
        cr_id=cr.cr_id, requirement_id=cr.requirement_id, to_version=cr.to_version, workspace=h.workspace,
        handoff_paths=h.handoff_paths or [], base_commit=h.base_commit, stage=h.stage, verdict=h.verdict,
        progress=h.progress or {}, checks=[s.ClosureCheckOut(**c) for c in (h.checks or [])], created_by=h.created_by,
        created_at=h.created_at.isoformat(), checked_by=h.checked_by,
        checked_at=h.checked_at.isoformat() if h.checked_at else None,
        simulator_command=f"python scripts/hve_core_simulator.py --workspace {h.workspace} --cr {cr.cr_id}")


def _package(session: Session, cr: ChangeRequestRow) -> ChangePackageRow:
    pkg = session.scalars(select(ChangePackageRow).where(ChangePackageRow.change_request_id == cr.id)
                          .order_by(ChangePackageRow.id.desc())).first()
    if pkg is None:
        raise HTTPException(404, "No change package for this change request")
    return pkg


def _cr_detail(session: Session, project: Project, r: ChangeRequestRow) -> s.ChangeRequestDetail:
    items = _items(session, r)
    current = {x.requirement_id: x.content_hash for x in repo_db.requirement_rows(session, project.id, current_only=True)}
    stale = [_approval_out(a, current.get(a.artifact_id)) for a in repo_db.approvals_for(session, project.id, r.requirement_id)
             if a.artifact_version == r.from_version]
    from hve_assurance.db.models import FindingRow

    contr = session.scalars(select(FindingRow).where(FindingRow.project_id == project.id, FindingRow.active.is_(True),
                                                     FindingRow.kind == "contradiction"))
    payload = r.payload or {}
    base = _cr_out(session, r, items)
    return s.ChangeRequestDetail(
        **base.model_dump(), reason=payload.get("reason"), requestor=payload.get("requestor"), date=payload.get("date"),
        open_questions=payload.get("open_questions", []), diff=s.ChangeDiffOut(**payload["diff"]),
        items=[_impact_out(i) for i in items], stale_approvals=stale,
        contradictions=[s.FindingOut(id=f.id, finding_id=f.finding_id, kind=f.kind, message=f.message, severity=f.severity,
                                     artifact_ids=f.artifact_ids or [], evidence=f.evidence, status=f.status)
                        for f in contr if r.requirement_id in (f.artifact_ids or [])],
        package=_package(session, r).payload)


app = create_app()


def openapi_json(path: Path) -> Path:
    import json

    path.write_text(json.dumps(create_app(seed=False).openapi(), indent=2), encoding="utf-8")
    return path
