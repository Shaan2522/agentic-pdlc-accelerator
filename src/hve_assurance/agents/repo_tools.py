"""Read-only repository access shared by agents: files, regex search, and citation verification.

An agent sees the repository's text files and the requirement documents, nothing else (no filesystem paths,
no writes). ``verify_citation`` is the deterministic check behind every passage an agent cites.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, BaseModel, Field

from hve_assurance.ingest.code_scanner import _is_test_file
from hve_assurance.textnorm import find_quote, normalize

TEXT_SUFFIXES = {".py", ".js", ".jsx", ".ts", ".tsx", ".yaml", ".yml", ".json", ".md", ".ini", ".toml", ".cfg",
                 ".txt", ".html"}
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".pytest_cache", ".venv", "test-results"}
MAX_FILE_BYTES = 300_000
LINE_PREFIX = re.compile(r"^\s*\d+\| ?")


class FileArgs(BaseModel):
    path: str = Field(description="Repository-relative path (or the requirements document path)")
    start: int = Field(1, ge=1, validation_alias=AliasChoices("start", "line_start"), description="First line (1-based)")
    end: int | None = Field(None, validation_alias=AliasChoices("end", "line_end"),
                            description="Last line (inclusive); at most 150 lines are returned")


class SearchArgs(BaseModel):
    pattern: str = Field(description="Case-insensitive regular expression or plain text")
    scope: Literal["code", "tests", "hve", "requirements", "all"] = Field(
        "all", description="code = non-test source files; hve = HVE RPI artifacts; requirements = BRD documents")


class Citation(BaseModel):
    path: str
    line_start: int
    line_end: int | None = None
    quote: str = Field(description="Verbatim text from the cited lines")


class RepoFiles:
    """Mixin: ``self.files`` (path -> text) and ``self.doc_paths`` must be set by ``init_files``."""

    files: dict[str, str]
    doc_paths: set[str]
    repo: Path | None

    def init_files(self, repo: Path | None, documents: list) -> None:
        self.repo = repo
        self.files = self._load_files(repo, documents)
        self.doc_paths = {doc.path for doc in documents}

    @staticmethod
    def _load_files(repo: Path | None, documents: list) -> dict[str, str]:
        files: dict[str, str] = {}
        if repo is not None and repo.exists():
            for p in sorted(repo.rglob("*")):
                rel = p.relative_to(repo)
                if (p.is_file() and p.suffix.lower() in TEXT_SUFFIXES and not SKIP_DIRS & set(rel.parts)
                        and p.stat().st_size <= MAX_FILE_BYTES):
                    try:
                        files[rel.as_posix()] = p.read_text(encoding="utf-8")
                    except UnicodeDecodeError:
                        continue
        for doc in documents:
            files[doc.path] = doc.text
        return files

    @staticmethod
    def _norm_path(path: str) -> str:
        return path.replace("\\", "/").strip().removeprefix("./")

    @staticmethod
    def _numbered(lines: list[str], start: int, end: int) -> str:
        return "\n".join(f"{i:>4}| {lines[i - 1]}" for i in range(start, end + 1))

    def read_file(self, a: FileArgs) -> dict:
        path = self._norm_path(a.path)
        text = self.files.get(path)
        if text is None:
            return {"error": f"no readable file {path!r}; use search_repo to find paths"}
        lines = text.splitlines()
        start = min(a.start, max(len(lines), 1))
        end = min(a.end or start + 149, start + 149, len(lines))
        return {"path": path, "line_start": start, "line_end": end, "total_lines": len(lines),
                "text": self._numbered(lines, start, end) if lines else ""}

    def _in_scope(self, path: str, scope: str) -> bool:
        hve = path.startswith(".copilot-tracking/")
        doc = path in self.doc_paths
        if scope == "all":
            return True
        if scope == "requirements":
            return doc
        if scope == "hve":
            return hve
        if scope == "tests":
            return _is_test_file(path)
        return not (hve or doc or _is_test_file(path) or path.endswith(".md"))

    def search_repo(self, a: SearchArgs) -> dict:
        try:
            rx = re.compile(a.pattern, re.I)
        except re.error:
            rx = re.compile(re.escape(a.pattern), re.I)
        hits, total = [], 0
        for path, text in self.files.items():
            if not self._in_scope(path, a.scope):
                continue
            for n, line in enumerate(text.splitlines(), 1):
                if rx.search(line):
                    total += 1
                    if len(hits) < 25:
                        hits.append({"path": path, "line": n, "text": line.strip()[:160]})
        return {"pattern": a.pattern, "scope": a.scope, "total_hits": total, "hits": hits}

    def verify_citation(self, c: Citation) -> dict:
        path = self._norm_path(c.path)
        # our own tools show lines as "  12| text": a copied prefix is formatting, not part of the quote
        quote = "\n".join(LINE_PREFIX.sub("", ln) for ln in c.quote.splitlines()).strip()
        out = {"path": path, "line_start": c.line_start, "line_end": c.line_end or c.line_start, "quote": quote}
        text = self.files.get(path)
        if text is None:
            return {**out, "verified": False, "reason": "file not found"}
        lines = text.splitlines()
        start, end = c.line_start, max(c.line_end or c.line_start, c.line_start)
        if start < 1 or start > len(lines):
            return {**out, "verified": False, "reason": "lines out of range"}
        if len(normalize(quote).strip()) < 8:
            return {**out, "verified": False, "reason": "quote too short to verify"}
        window = "\n".join(lines[max(0, start - 3):min(len(lines), end + 2)])
        ok = find_quote(window, quote) is not None
        return {**out, "verified": ok, "reason": None if ok else "quote not found at the cited lines"}
