"""SIMULATED HVE Core run for demos and tests. This is NOT HVE Core.

HVE Core (rpi-research -> rpi-plan -> rpi-implement -> rpi-review) runs as GitHub Copilot agents in VS Code and
cannot be driven from here. This script plays its part so the orchestrator's handoff and closure check can be
demonstrated end to end: it applies a prepared change set (``data/<dataset>/hve_simulation/<CR>/``) to the
workspace HVE Assurance handed the change package to, commits it with HVE task IDs, and regenerates the JUnit
results. With a real HVE Core, run its RPI agents on the handoff file instead; nothing else changes.

Usage:
    python scripts/hve_core_simulator.py --workspace build/hve_workspace/KYC-POC --cr CR-002 \
        [--dataset data/kyc_poc] [--leave-out docs/support-macros.md ...]

``--leave-out`` skips files, to demonstrate an incomplete implementation that the closure check catches.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AUTHOR = ("HVE Core (simulated)", "hve-core-simulator@example.invalid")


def _git(repo: Path, args: list[str], date: str | None = None) -> None:
    env = {**os.environ, "GIT_AUTHOR_NAME": AUTHOR[0], "GIT_AUTHOR_EMAIL": AUTHOR[1],
           "GIT_COMMITTER_NAME": AUTHOR[0], "GIT_COMMITTER_EMAIL": AUTHOR[1]}
    if date:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = date
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True, env=env)


def simulate(workspace: Path, cr_id: str, dataset: Path, leave_out: set[str] | None = None) -> dict:
    leave_out = leave_out or set()
    sim = dataset / "hve_simulation" / cr_id
    manifest = json.loads((sim / "manifest.json").read_text(encoding="utf-8"))
    if not workspace.exists():
        raise SystemExit(f"Workspace not found: {workspace}. Hand the change off in HVE Assurance first.")
    if not list((workspace / ".copilot-tracking" / "handoff").rglob("*.md")):
        raise SystemExit("No handoff in the workspace. Hand the change off in HVE Assurance first.")
    git = (workspace / ".git").exists()
    applied, skipped = [], []
    for commit in manifest["commits"]:
        paths = [p for p in commit["paths"] if p not in leave_out]
        skipped += [p for p in commit["paths"] if p in leave_out]
        for rel in paths:
            dst = workspace / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(sim / "files" / rel, dst)
        applied += paths
        if git and paths:
            _git(workspace, ["add", "--", *paths])
            staged = subprocess.run(["git", "-C", str(workspace), "diff", "--cached", "--quiet"]).returncode
            if staged:                       # re-running the simulation commits only what is new
                _git(workspace, ["commit", "-q", "-m", commit["subject"]], commit["date"])
    results = workspace / "test-results"
    results.mkdir(exist_ok=True)
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-o", "junit_family=xunit2",
         f"--junitxml={results / 'junit.xml'}"],
        cwd=workspace, capture_output=True, text=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    tests = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else proc.stderr.strip()[-200:]
    return {"label": manifest["label"], "applied": applied, "skipped": skipped, "tests": tests}


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workspace", type=Path, required=True)
    ap.add_argument("--cr", required=True)
    ap.add_argument("--dataset", type=Path, default=ROOT / "data" / "kyc_poc")
    ap.add_argument("--leave-out", action="append", default=[])
    args = ap.parse_args()
    ws = args.workspace if args.workspace.is_absolute() else ROOT / args.workspace
    out = simulate(ws, args.cr, args.dataset, set(args.leave_out))
    print(f"*** {out['label']} ***")
    print(f"applied {len(out['applied'])} file(s); left out: {', '.join(out['skipped']) or 'none'}")
    print(f"sample tests: {out['tests']}  (the seeded REQ-015 failure is expected)")
    print("Next: run the closure check in HVE Assurance.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
