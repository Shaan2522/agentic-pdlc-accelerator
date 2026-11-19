"""Command-line interface: ``hve-assurance <command>``."""

from __future__ import annotations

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
        run = run_demo(dataset, out, provider, store)
    finally:
        store.close()

    reqs = run.extraction.requirements
    typer.echo(f"Provider: {provider.name} | Graph: {store.backend}")
    typer.echo(f"Requirements extracted: {len(reqs)} "
               f"(with source passage: {sum(1 for r in reqs if r.source_pointer and r.source_pointer.line_start)})")
    typer.echo(f"Acceptance criteria: {sum(len(r.acceptance_criteria) for r in reqs)} "
               f"(generated: {sum(1 for r in reqs for a in r.acceptance_criteria if a.origin == 'generated')})")
    counts = {s: sum(1 for x in run.summaries if x.assurance_status.value == s) for s in ("green", "amber", "red")}
    typer.echo(f"RTM: green={counts['green']} amber={counts['amber']} red={counts['red']}")
    typer.echo(f"Findings: {len(run.findings)}")
    for name, path in run.outputs.items():
        typer.echo(f"  {name}: {path}")


if __name__ == "__main__":
    app()
