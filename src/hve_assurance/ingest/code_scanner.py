"""Repository scanner: code artifacts and test cases (spec Features 1, 10).

* Code files -> ``CodeArtifact`` with symbols and module-level constants (source text kept verbatim).
* Python tests -> ``TestCase`` with docstring, declared criterion IDs (docstring, comments,
  ``@pytest.mark.verifies(...)``), assertions, literal values and imported repo files.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from pathlib import Path

from hve_assurance.hashing import file_hash
from hve_assurance.ids import EXPLICIT_AC_ID
from hve_assurance.models import CodeArtifact, TestCase

CODE_EXTENSIONS = {".py": "python", ".js": "javascript", ".ts": "typescript", ".jsx": "javascript",
                   ".tsx": "typescript", ".yaml": "yaml", ".yml": "yaml", ".json": "json"}
SKIP_DIRS = {".git", ".copilot-tracking", "__pycache__", "node_modules", ".venv", "test-results", ".pytest_cache"}
JS_CONST = re.compile(r"^\s*(?:export\s+)?const\s+([A-Z][A-Z0-9_]*)\s*=\s*(.+?);?\s*(?://.*)?$", re.M)
JS_FUNC = re.compile(r"^\s*(?:export\s+)?function\s+(\w+)", re.M)


@dataclass
class RepoScan:
    code: list[CodeArtifact] = field(default_factory=list)
    tests: list[TestCase] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def code_by_path(self) -> dict[str, CodeArtifact]:
        return {c.path: c for c in self.code}


def _is_test_file(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1]
    return rel.endswith(".py") and (name.startswith("test_") or name.endswith("_test.py"))


def _walk(repo: Path):
    for p in sorted(repo.rglob("*")):
        if p.is_file() and not any(part in SKIP_DIRS for part in p.relative_to(repo).parts):
            yield p, p.relative_to(repo).as_posix()


def _python_code(text: str) -> tuple[list[str], dict[str, str]]:
    tree = ast.parse(text)
    symbols, constants = [], {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            symbols.append(node.name)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id.isupper():
                    constants[t.id] = ast.get_source_segment(text, node.value) or ""
    return symbols, constants


def _resolve_module(repo: Path, module: str) -> list[str]:
    rel = module.replace(".", "/")
    for cand in (f"src/{rel}.py", f"{rel}.py", f"src/{rel}/__init__.py", f"{rel}/__init__.py"):
        if (repo / cand).is_file():
            return [cand]
    return []


def _imports(repo: Path, tree: ast.Module) -> list[str]:
    files: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                files += _resolve_module(repo, a.name)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found = []
            for a in node.names:            # `from pkg import submodule`
                found += _resolve_module(repo, f"{node.module}.{a.name}")
            files += found or _resolve_module(repo, node.module)
    return [f for f in dict.fromkeys(files) if not f.endswith("__init__.py")]


def _decorator_ids(fn: ast.FunctionDef) -> list[str]:
    out = []
    for dec in fn.decorator_list:
        for node in ast.walk(dec):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                out += EXPLICIT_AC_ID.findall(node.value)
    return out


def _literals(fn: ast.FunctionDef) -> list[str]:
    out = []
    for node in ast.walk(fn):
        if isinstance(node, ast.BinOp) and all(isinstance(n, (ast.Constant, ast.BinOp, ast.Name))
                                              for n in (node.left, node.right)):
            out.append(ast.unparse(node))
        elif isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            out.append(repr(node.value))
    return list(dict.fromkeys(out))


def _tests_in(repo: Path, rel: str, text: str, project_id: str) -> list[TestCase]:
    tree = ast.parse(text)
    imported = _imports(repo, tree)
    lines = text.splitlines()
    out = []

    def make(fn: ast.FunctionDef, cls: str | None) -> TestCase:
        doc = ast.get_docstring(fn)
        body_src = "\n".join(lines[fn.lineno - 1: fn.end_lineno])
        comments = " ".join(re.findall(r"#(.*)", body_src))
        declared = list(dict.fromkeys(EXPLICIT_AC_ID.findall(doc or "") + EXPLICIT_AC_ID.findall(comments)
                                      + _decorator_ids(fn)))
        tid = "::".join([rel, *([cls] if cls else []), fn.name])
        return TestCase(
            id=tid, project_id=project_id, name=fn.name, file=rel, classname=cls, title=fn.name, source=rel,
            declared_criteria=declared, docstring=doc,
            assertions=[ast.unparse(n.test) for n in ast.walk(fn) if isinstance(n, ast.Assert)],
            imported_files=imported, literals=_literals(fn),
            content_hash=file_hash(body_src.encode("utf-8")))

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            out.append(make(node, None))
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            for sub in node.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)) and sub.name.startswith("test"):
                    out.append(make(sub, node.name))
    return out


def scan_repo(repo: Path, project_id: str = "default") -> RepoScan:
    scan = RepoScan()
    for path, rel in _walk(repo):
        ext = path.suffix.lower()
        if ext not in CODE_EXTENSIONS:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if _is_test_file(rel):
            try:
                scan.tests += _tests_in(repo, rel, text, project_id)
            except SyntaxError as exc:
                scan.warnings.append(f"{rel}: cannot parse test module ({exc})")
            continue
        if rel.split("/")[0] in {"tests", "test"} or rel.endswith("conftest.py"):
            continue
        symbols: list[str] = []
        constants: dict[str, str] = {}
        language = CODE_EXTENSIONS[ext]
        try:
            if language == "python":
                symbols, constants = _python_code(text)
            elif language in {"javascript", "typescript"}:
                symbols = JS_FUNC.findall(text)
                constants = {k: v.strip() for k, v in JS_CONST.findall(text)}
        except SyntaxError as exc:
            scan.warnings.append(f"{rel}: cannot parse ({exc})")
        if rel.endswith("__init__.py") and not symbols and not constants:
            continue
        scan.code.append(CodeArtifact(id=rel, project_id=project_id, title=rel, path=rel, language=language,
                                      symbols=symbols, constants=constants, source=rel,
                                      content_hash=file_hash(path.read_bytes())))
    return scan
