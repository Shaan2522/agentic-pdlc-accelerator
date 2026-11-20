"""Build the sample KYC repository with real git history and fresh JUnit results.

Copies ``data/kyc_poc/repo`` to ``build/kyc_poc_repo`` (gitignored), runs ``git init`` there and
creates commits whose subjects reference the HVE task IDs and plan steps, then runs the sample
test suite to produce ``test-results/junit.xml``. The project repository never contains a nested
``.git`` (see CLAUDE.md).

Usage:
    python scripts/build_sample_repo.py [--update-data-junit]
"""

from __future__ import annotations

import argparse
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data" / "kyc_poc" / "repo"
TARGET = ROOT / "build" / "kyc_poc_repo"

# (subject, files or directories, author date)
COMMITS: list[tuple[str, list[str], str]] = [
    ("chore: project scaffold and existing API contract",
     ["pytest.ini", "src/kyc/__init__.py", "api/openapi.yaml"], "2026-11-09T09:00:00+00:00"),
    ("HVE-TASK-007 P01-T01 P01-T02: enforce PDF type and 5 MB size limit with clear messages",
     ["src/kyc/config.py", "src/kyc/upload_validator.py", "tests/test_upload_validator.py"], "2026-11-12T10:00:00+00:00"),
    ("HVE-TASK-007 P02-T01 P02-T02: malware scan and AES-256 encrypted storage",
     ["src/kyc/scanner.py", "src/kyc/storage.py", "src/kyc/api.py", "tests/test_scanner_storage.py"],
     "2026-11-12T14:00:00+00:00"),
    ("HVE-TASK-008 P01-T02: audit trail for upload attempts",
     ["src/kyc/audit.py", "tests/test_api.py"], "2026-11-12T16:00:00+00:00"),
    ("HVE-TASK-008 P01-T03: keyboard-operable upload form",
     ["frontend/upload_form.js"], "2026-11-12T17:00:00+00:00"),
    ("docs: HVE RPI tracking artifacts", [".copilot-tracking"], "2026-11-13T09:00:00+00:00"),
    ("docs: customer help centre, support macros and release notes", ["docs"], "2026-11-13T09:30:00+00:00"),
]
AUTHOR = ("HVE Sample Bot", "sample-bot@example.invalid")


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


def build(update_data_junit: bool = False, source: Path = SOURCE, target: Path = TARGET) -> Path:
    if not source.exists():
        raise SystemExit(f"Sample repo source not found: {source}")
    _rmtree(target)
    shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache", "test-results"))

    _git(target, ["init", "-q", "-b", "main"])
    _git(target, ["config", "user.name", AUTHOR[0]])
    _git(target, ["config", "user.email", AUTHOR[1]])
    _git(target, ["config", "core.autocrlf", "false"])
    for subject, paths, date in COMMITS:
        _git(target, ["add", "--", *paths])
        _git(target, ["commit", "-q", "-m", subject], date)
    _git(target, ["add", "-A"])
    status = subprocess.run(["git", "-C", str(target), "status", "--porcelain"], capture_output=True, text=True).stdout
    if status.strip():
        _git(target, ["commit", "-q", "-m", "chore: remaining files"], "2026-11-13T10:00:00+00:00")

    results = target / "test-results"
    results.mkdir(exist_ok=True)
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-o", "junit_family=xunit2",
         f"--junitxml={results / 'junit.xml'}"],
        cwd=target, capture_output=True, text=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    summary = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else proc.stderr.strip()
    print(f"Sample tests: {summary}  (exit {proc.returncode}; one failure is expected)")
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--update-data-junit", action="store_true",
                        help="Copy the fresh junit.xml back into data/kyc_poc/repo/test-results/")
    build(parser.parse_args().update_data_junit)
