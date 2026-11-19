"""Local git metadata parser: commits with their changed files.

Only reads a repository whose own ``.git`` lives at ``repo`` - it must never fall through to a
parent repository (the sample repo lives inside this project's repo).
"""

from __future__ import annotations

import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

STEP_REF = re.compile(r"\bP\d{2}-T\d{2}\b")


@dataclass
class Commit:
    sha: str
    author: str
    date: str
    subject: str
    files: list[str] = field(default_factory=list)

    def mentions(self, token: str) -> bool:
        return token in self.subject

    @property
    def step_refs(self) -> list[str]:
        return STEP_REF.findall(self.subject)


def read_git_log(repo: Path) -> list[Commit] | None:
    """Return commits (oldest first), or None if ``repo`` is not itself a git repository."""
    if not (repo / ".git").exists() or shutil.which("git") is None:
        return None
    fmt = "%x1e%H%x1f%an%x1f%aI%x1f%s"
    proc = subprocess.run(["git", "-C", str(repo), "log", "--reverse", "--name-only", "--no-renames",
                           f"--pretty=format:{fmt}"], capture_output=True, text=True, encoding="utf-8", check=False)
    if proc.returncode != 0:
        return None
    commits = []
    for record in proc.stdout.split("\x1e"):
        record = record.strip("\n")
        if not record:
            continue
        header, _, rest = record.partition("\n")
        sha, author, date, subject = header.split("\x1f", 3)
        files = [f.strip() for f in rest.splitlines() if f.strip()]
        commits.append(Commit(sha, author, date, subject, files))
    return commits
