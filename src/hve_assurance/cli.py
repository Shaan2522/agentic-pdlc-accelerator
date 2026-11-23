"""Command-line interface: ``hve-assurance <command>``."""

from __future__ import annotations

from collections import Counter

from pathlib import Path

import typer

from hve_assurance import __version__
from hve_assurance.config import REPO_ROOT

app = typer.Typer(add_completion=False, no_args_is_help=True,
                  help="HVE Assurance - requirement traceability and change-impact intelligence for HVE Core.")

DEFAULT_DATASET = REPO_ROOT / "data" / "kyc_poc"
DEFAULT_OUT = REPO_ROOT / "out"


@app.callback()
def main() -> None:
    """AI proposes, deterministic evidence verifies, humans approve."""
    import sys

    for stream in (sys.stdout, sys.stderr):        # Windows consoles default to cp1252
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


@app.command()
def version() -> None:
    """Print the version."""
    typer.echo(__version__)


@app.command()
def demo(
    dataset: Path = typer.Option(DEFAULT_DATASET, help="Dataset root (expects brd/ inside)."),
    out: Path = typer.Option(DEFAULT_OUT, help="Output directory."),
    llm: str = typer.Option(None, help="LLM provider: offline | azure (default from env)."),
    backend: str = typer.Option(None, help="Graph backend: memory | neo4j (default from env)."),
    repo: Path = typer.Option(None, help="Repository to ingest (default: build/<dataset>_repo, else <dataset>/repo)."),
) -> None:
    """Run the end-to-end assurance scenario and write the RTM and reports."""
    from hve_assurance.ai.llm import get_provider
    from hve_assurance.graph.store import get_store
    from hve_assurance.pipeline import run_demo

    try:
        provider = get_provider(llm)
        store = get_store(backend)
    except (ValueError, NotImplementedError) as exc:
        typer.secho(f"Error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from exc
    try:
        run = run_demo(dataset, out, provider, store, repo=repo)
    finally:
        store.close()

    reqs = run.extraction.requirements
    typer.echo(f"Provider: {provider.name} | Graph: {store.backend}")
    typer.echo(f"Repository: {run.repo} (git commits: {run.git_commits if run.git_commits is not None else 'none'})")
    typer.echo(f"HVE tasks: {len(run.hve.tasks)} | plan steps: {len(run.hve.steps)} | "
               f"review findings: {len(run.hve.review_findings)}")
    failed = sum(1 for e in run.executions if e.outcome in ('failed', 'error'))
    typer.echo(f"Code files: {len(run.scan.code)} | tests: {len(run.scan.tests)} | "
               f"executions: {len(run.executions)} ({failed} failing)")
    by_status: dict[str, int] = {}
    for link in run.linking.links:
        by_status[link.status.value] = by_status.get(link.status.value, 0) + 1
    typer.echo(f"Trace links: {len(run.linking.links)} " + str(dict(sorted(by_status.items()))))
    typer.echo(f"Requirements extracted: {len(reqs)} "
               f"(with source passage: {sum(1 for r in reqs if r.source_pointer and r.source_pointer.line_start)})")
    typer.echo(f"Acceptance criteria: {sum(len(r.acceptance_criteria) for r in reqs)} "
               f"(generated: {sum(1 for r in reqs for a in r.acceptance_criteria if a.origin == 'generated')})")
    counts = {s: sum(1 for x in run.summaries if x.assurance_status.value == s) for s in ("green", "amber", "red")}
    typer.echo(f"RTM: green={counts['green']} amber={counts['amber']} red={counts['red']}")
    for a in run.agent_runs:
        out = a.output or {}
        added, summary = out.get("added", []), out.get("summary") or {}
        if a.agent == "impact-analyst":
            what = (f"{out.get('subject')}: proposed {len(added)} additional impact item(s)"
                    + (f" ({', '.join(added)})" if added else "")
                    + (f", dropped {len(out.get('dropped', []))}" if out.get("dropped") else ""))
        elif summary:
            what = (f"assessed {summary.get('link-assessment', 0)} proposed link(s), drafted "
                    f"{summary.get('test-stub', 0)} test(s), reviewed {summary.get('orphan-test', 0)} orphan test(s)")
            verdicts = Counter(p["verdict"] for p in out.get("proposals", []) if p["kind"] == "link-assessment")
            what += f" [{', '.join(f'{k}={v}' for k, v in sorted(verdicts.items()))}]" if verdicts else ""
        else:
            what = f"proposed {len(added)}" + (f" ({', '.join(added)})" if added else "")
        typer.echo(f"Agent {a.agent} [{a.brain}]: {a.status}, {a.tool_calls} tool calls, {what}")
    typer.echo(f"Findings: {len(run.findings)}")
    for name, path in run.outputs.items():
        typer.echo(f"  {name}: {path}")


@app.command()
def evaluate(
    llm: str = typer.Option("offline", help="offline | groq | azure"),
    dataset: Path = typer.Option(DEFAULT_DATASET, help="Dataset root with ground_truth.json."),
    record_first_run: bool = typer.Option(False, help="Record the tracked first run of a held-out dataset "
                                                       "(eval/holdout/; never overwritten)."),
) -> None:
    """Evaluate against the ground truth (metric definitions in docs/metrics.md)."""
    from datetime import datetime, timezone

    from hve_assurance.evaluation import evaluate as run_eval, render_table, save_result

    try:
        result = run_eval(dataset, llm)
        result["evaluated_at"] = datetime.now(timezone.utc).isoformat()
        written = save_result(result, record_first_run=record_first_run)
    except (ValueError, FileExistsError) as exc:
        typer.secho(f"Error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2) from exc
    typer.echo(f"Dataset: {result['dataset']} ({'held-out' if result['held_out'] else 'development'})")
    for p in written:
        typer.echo(f"wrote {p}")
    typer.echo(render_table([result]))
    typer.echo("ALL TARGETS MET" if result["all_targets_met"] else f"TARGETS MISSED: {result['target_checks']}")
    raise typer.Exit(code=0 if result["all_targets_met"] else 1)


@app.command()
def serve(host: str = typer.Option("127.0.0.1", envvar="HVE_HOST"), port: int = typer.Option(8000, envvar="HVE_PORT"),
          reload: bool = typer.Option(False, help="Auto-reload on code changes (development).")) -> None:
    """Run the FastAPI backend (serves the built React app from web/dist when present)."""
    import uvicorn

    uvicorn.run("hve_assurance.api.app:app", host=host, port=port, reload=reload)


@app.command("llm-check")
def llm_check(provider: str = typer.Option("azure", help="groq or azure")) -> None:
    """Check an LLM provider end to end: DNS, auth, strict JSON schema, tool calling. Never prints secrets."""
    import socket
    import time
    from urllib.parse import urlparse

    from hve_assurance.ai.llm import get_provider
    from hve_assurance.config import load_settings

    s = load_settings()
    try:
        p = get_provider(provider, s)
    except ValueError as exc:
        typer.echo(f"not configured: {exc}")
        raise typer.Exit(1)
    host = urlparse(str(p.client.base_url)).hostname or ""
    typer.echo(f"provider: {p.name} | client: {type(p.client).__name__} | host: *.{host.split('.', 1)[-1]}")
    try:
        socket.getaddrinfo(host, 443)
        typer.echo("dns: ok")
    except OSError:
        typer.echo("dns: FAILED - the endpoint host does not resolve. Copy the endpoint exactly from the Azure portal "
                   "(resource > Keys and Endpoint).")
        raise typer.Exit(1)
    ok = True

    def step(label, fn):
        nonlocal ok
        t = time.perf_counter()
        try:
            result = fn()
            typer.echo(f"{label}: ok ({time.perf_counter() - t:.1f}s) {result}")
        except Exception as exc:  # report and continue
            ok = False
            typer.echo(f"{label}: FAILED {type(exc).__name__}: {str(exc)[:300]}")

    c, m = p.client, p.model
    step("chat", lambda: f"model={c.chat.completions.create(model=m, messages=[{'role': 'user', 'content': 'Say ready'}], max_completion_tokens=300).model}")
    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False}
    step("json_schema", lambda: c.chat.completions.create(
        model=m, messages=[{"role": "user", "content": "Return ok=true."}], max_completion_tokens=300,
        response_format={"type": "json_schema", "json_schema": {"name": "t", "strict": True, "schema": schema}}
    ).choices[0].message.content)
    tools = [{"type": "function", "function": {"name": "ping", "description": "Ping",
                                               "parameters": {"type": "object", "properties": {"n": {"type": "integer"}},
                                                              "required": ["n"]}}}]
    step("tool_calling", lambda: [(t.function.name, t.function.arguments) for t in (c.chat.completions.create(
        model=m, messages=[{"role": "user", "content": "Call ping with n=3."}], tools=tools, tool_choice="auto"
    ).choices[0].message.tool_calls or [])])
    raise typer.Exit(0 if ok else 1)


@app.command("db-upgrade")
def db_upgrade() -> None:
    """Apply database migrations (Alembic) to DATABASE_URL / HVE_DATABASE_URL."""
    from hve_assurance.db.session import Database, describe, ping

    db = Database()
    info = describe(db.engine)
    if not ping(db.engine):
        typer.secho(f"Error: cannot connect to {info['backend']} database {info['database']!r} on {info['host']}",
                    fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2)
    db.migrate()
    typer.echo(f"Migrated {info['backend']} database {info['database']!r} to head")


def _orchestration(project_id: str, cr_id: str):
    """Open the system of record for a handoff command (migrated, project and change request looked up)."""
    from hve_assurance.api import handoff_service as hs
    from hve_assurance.db.models import Project
    from hve_assurance.db.session import Database, describe, ping

    db = Database()
    if not ping(db.engine):
        info = describe(db.engine)
        typer.secho(f"Error: cannot connect to {info['backend']} database {info['database']!r}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=2)
    db.migrate()
    return db, hs, Project


def _print_handoff(h, cr_id: str) -> None:
    marks = {"pass": "met", "fail": "GAP", "human": "needs a person", "warn": "advisory"}
    typer.echo(f"{cr_id}: stage {h.stage} | verdict {h.verdict or 'not checked'} | workspace {h.workspace}")
    for c in h.checks or []:
        typer.echo(f"  [{marks[c['status']]}] {c['title']}{'' if c['blocking'] else ' (advisory)'}")
        if c["status"] != "pass":
            for d in c["details"][:5]:
                typer.echo(f"      - {d}")
            if c["action"]:
                typer.echo(f"      next: {c['action']}")


@app.command()
def handoff(cr_id: str = typer.Argument(..., help="Applied change request, e.g. CR-002"),
            actor: str = typer.Option(..., help="Who hands it off (written to the audit log)"),
            project: str = typer.Option("KYC-POC", help="Project ID")) -> None:
    """Hand an applied change request's package to HVE Core (writes it into the project's repository workspace)."""
    from hve_assurance.api.service import ChangeRequestConflict
    from hve_assurance.graph.sync import GraphSync

    db, hs, Project = _orchestration(project, cr_id)
    with db.session() as s:
        p = s.get(Project, project)
        if p is None:
            raise typer.BadParameter(f"Project {project} not found", param_hint="--project")
        try:
            h = hs.hand_off(s, p, hs.get_change_request(s, p, cr_id), actor)
        except (LookupError, ChangeRequestConflict) as exc:
            typer.secho(f"Error: {exc}", fg=typer.colors.RED, err=True)
            raise typer.Exit(code=1) from exc
        typer.echo(f"Handed {cr_id} to HVE Core: {h.workspace}/{h.handoff_paths[0]}")
        typer.echo(f"Run rpi-research on that file. Demo only (simulated HVE Core): "
                   f"python scripts/hve_core_simulator.py --workspace {h.workspace} --cr {cr_id}")
        GraphSync().sync(s, project)


@app.command("closure-check")
def closure_check(cr_id: str = typer.Argument(..., help="Handed-off change request, e.g. CR-002"),
                  actor: str = typer.Option(..., help="Who runs the check (written to the audit log)"),
                  project: str = typer.Option("KYC-POC", help="Project ID"),
                  provider: str | None = typer.Option(None, help="AI provider for re-ingestion (default: the project's)")) -> None:
    """Re-ingest the workspace and check the change package's definition of done. Exit code 0 only when closed."""
    from hve_assurance.api.service import ChangeRequestConflict
    from hve_assurance.graph.sync import GraphSync

    db, hs, Project = _orchestration(project, cr_id)
    with db.session() as s:
        p = s.get(Project, project)
        if p is None:
            raise typer.BadParameter(f"Project {project} not found", param_hint="--project")
        try:
            cr = hs.get_change_request(s, p, cr_id)
            h = hs.get_handoff(s, p, cr)
            if h is None:
                raise ChangeRequestConflict(f"{cr_id} has not been handed off yet (hve-assurance handoff {cr_id})")
            h = hs.check_closure(s, p, cr, h, actor, provider)
        except (LookupError, ChangeRequestConflict) as exc:
            typer.secho(f"Error: {exc}", fg=typer.colors.RED, err=True)
            raise typer.Exit(code=1) from exc
        _print_handoff(h, cr_id)
        GraphSync().sync(s, project)
        verdict = h.verdict
    raise typer.Exit(0 if verdict == "closed" else 3)


@app.command()
def openapi(out: Path = typer.Option(REPO_ROOT / "web" / "openapi.json", help="Where to write the schema.")) -> None:
    """Write the OpenAPI schema (used to generate the React client types)."""
    from hve_assurance.api.app import openapi_json

    out.parent.mkdir(parents=True, exist_ok=True)
    typer.echo(f"Wrote {openapi_json(out)}")


if __name__ == "__main__":
    app()
