"""Evaluation integrity: the offline provider must use generic rules only (plan item #11)."""

import re

from hve_assurance.config import REPO_ROOT

OFFLINE_RULE_MODULES = [
    REPO_ROOT / "src" / "hve_assurance" / "ai" / "llm.py",
    REPO_ROOT / "src" / "hve_assurance" / "ai" / "offline.py",
]
FORBIDDEN = re.compile(r"REQ-|kyc", re.IGNORECASE)


def test_offline_modules_contain_no_dataset_literals():
    for path in OFFLINE_RULE_MODULES:
        assert path.exists(), path
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            assert not FORBIDDEN.search(line), f"{path.name}:{n}: {line.strip()}"
