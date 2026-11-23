"""Build a dataset's sample repository with real git history and fresh JUnit results.

Copies ``data/<dataset>/repo`` to ``build/<dataset>_repo`` (gitignored), runs ``git init`` there and
replays the commits listed in ``data/<dataset>/sample_repo.json`` (subjects reference the HVE task
IDs and plan steps), then runs the sample test suite to produce ``test-results/junit.xml``. The
project repository never contains a nested ``.git`` (see CLAUDE.md).

Usage:
    python scripts/build_sample_repo.py [--dataset data/kyc_poc] [--update-data-junit]
    python scripts/build_sample_repo.py --all          # every dataset under data/ that has a sample_repo.json
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATASET = ROOT / "data" / "kyc_poc"
SOURCE = DEFAULT_DATASET / "repo"
TARGET = ROOT / "build" / "kyc_poc_repo"
AUTHOR = ("HVE Sample Bot", "sample-bot@example.invalid")


def load_spec(dataset: Path) -> dict:
    """``sample_repo.json``: ``{"commits": [{"subject", "paths", "date"}], "expected_failures": n}``."""
    return json.loads((dataset / "sample_repo.json").read_text(encoding="utf-8"))


def commits_for(dataset: Path) -> list[tuple[str, list[str], str]]:
    return [(c["subject"], c["paths"], c["date"]) for c in load_spec(dataset)["commits"]]


COMMITS = commits_for(DEFAULT_DATASET)


def _rmtree(path: Path) -> None:
    def onerror(func, p, _exc):          # git marks pack files read-only on Windows
        os.chmod(p, stat.S_IWRITE)
        func(p)
    if path.exists():
        shutil.rmtree(path, onexc=onerror) if sys.version_info >= (3, 12) else shutil.rmtree(path, onerror=onerror)


def _git(target: Path, args: list[str], date: str | None = None) -> None:
    env = {**os.environ, "GIT_AUTHOR_NAME": AUTHOR[0], "GIT_AUTHOR_EMAIL": AUTHOR[1],
           "GIT_COMMITTER_NAME": AUTHOR[0], "GIT_COMMITTER_EMAIL": AUTHOR[1]}
    if date:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = date
    subprocess.run(["git", "-C", str(target), *args], check=True, env=env, capture_output=True, text=True)


def build(update_data_junit: bool = False, source: Path = SOURCE, target: Path = TARGET,
          commits: list[tuple[str, list[str], str]] | None = None, expected_failures: int = 1) -> Path:
    if not source.exists():
        raise SystemExit(f"Sample repo source not found: {source}")
    commits = COMMITS if commits is None else commits
    _rmtree(target)
    shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", "test-results"))

    _git(target, ["init", "-q", "-b", "main"])
    _git(target, ["config", "user.name", AUTHOR[0]])
    _git(target, ["config", "user.email", AUTHOR[1]])
    _git(target, ["config", "core.autocrlf", "false"])
    for subject, paths, date in commits:
        _git(target, ["add", "--", *paths])
        _git(target, ["commit", "-q", "-m", subject], date)
    _git(target, ["add", "-A"])
    status = subprocess.run(["git", "-C", str(target), "status", "--porcelain"], capture_output=True, text=True).stdout
    if status.strip():
        last = commits[-1][2] if commits else "2026-11-13T10:00:00+00:00"
        _git(target, ["commit", "-q", "-m", "chore: remaining files"], last)

    results = target / "test-results"
    results.mkdir(exist_ok=True)
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-o", "junit_family=xunit2",
         f"--junitxml={results / 'junit.xml'}"],
        cwd=target, capture_output=True, text=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    summary = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else proc.stderr.strip()
    print(f"Sample tests: {summary}  (exit {proc.returncode}; {expected_failures} failure(s) expected)")
    if not (results / "junit.xml").exists():
        raise SystemExit("JUnit report was not produced")

    if update_data_junit:
        dest = source / "test-results" / "junit.xml"
        dest.parent.mkdir(exist_ok=True)
        shutil.copyfile(results / "junit.xml", dest)
        print(f"Updated {dest}")
    log = subprocess.run(["git", "-C", str(target), "log", "--oneline"], capture_output=True, text=True).stdout
    print(f"Built {target} with {len(log.splitlines())} commits")
    return target


def build_dataset(dataset: Path, update_data_junit: bool = False) -> Path:
    spec = load_spec(dataset)
    return build(update_data_junit, dataset / "repo", ROOT / "build" / f"{dataset.name}_repo",
                 commits_for(dataset), spec.get("expected_failures", 0))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET, help="Dataset directory (default data/kyc_poc)")
    parser.add_argument("--all", action="store_true", help="Build every dataset under data/ with a sample_repo.json")
    parser.add_argument("--update-data-junit", action="store_true",
                        help="Copy the fresh junit.xml back into data/<dataset>/repo/test-results/")
    a = parser.parse_args()
    datasets = sorted(p.parent for p in (ROOT / "data").glob("*/sample_repo.json")) if a.all else [a.dataset.resolve()]
    for ds in datasets:
        build_dataset(ds, a.update_data_junit)
