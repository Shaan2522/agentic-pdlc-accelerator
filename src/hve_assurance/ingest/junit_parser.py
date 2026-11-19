"""JUnit XML test-result parser (pytest ``--junitxml`` and generic JUnit).

Execution results are the only source of pass/fail (CLAUDE.md invariant 4).
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Iterable
from pathlib import Path

from hve_assurance.hashing import file_hash
from hve_assurance.models import TestExecution


def candidate_test_ids(classname: str, name: str) -> list[str]:
    """Possible ``path.py::[Class::]name`` IDs for a JUnit (classname, name) pair."""
    parts = [p for p in classname.split(".") if p]
    out = []
    for split in range(len(parts), 0, -1):
        path = "/".join(parts[:split]) + ".py"
        rest = parts[split:]
        out.append("::".join([path, *rest, name]))
    return out


def resolve_test_id(classname: str, name: str, known: Iterable[str]) -> str | None:
    known_set = set(known)
    base = name.split("[")[0]          # parametrized ids: test_x[param]
    for cand in candidate_test_ids(classname, base):
        if cand in known_set:
            return cand
    return None


def parse_junit(path: Path, report_name: str, known_test_ids: Iterable[str] = (),
                project_id: str = "default") -> tuple[list[TestExecution], list[str]]:
    """Return (executions, unresolved test names)."""
    data = path.read_bytes()
    root = ET.fromstring(data)
    suites = [root] if root.tag == "testsuite" else root.iter("testsuite")
    known = list(known_test_ids)
    executions: list[TestExecution] = []
    unresolved: list[str] = []
    report_hash = file_hash(data)
    for suite in suites:
        timestamp = suite.get("timestamp")
        for case in suite.iter("testcase"):
            classname, name = case.get("classname", ""), case.get("name", "")
            if case.find("failure") is not None:
                outcome, node = "failed", case.find("failure")
            elif case.find("error") is not None:
                outcome, node = "error", case.find("error")
            elif case.find("skipped") is not None:
                outcome, node = "skipped", case.find("skipped")
            else:
                outcome, node = "passed", None
            test_id = resolve_test_id(classname, name, known) if known else None
            if test_id is None:
                unresolved.append(f"{classname}::{name}")
                test_id = candidate_test_ids(classname, name)[0] if classname else name
            message = (node.get("message") or (node.text or "")[:300]) if node is not None else None
            executions.append(TestExecution(
                id=f"EXEC:{report_name}:{test_id}", project_id=project_id, test_id=test_id, outcome=outcome,
                duration_s=float(case.get("time") or 0.0), message=message, report=report_name,
                source=report_name, content_hash=report_hash, executed_at=timestamp))
    return executions, unresolved
