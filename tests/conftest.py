import json

import pytest

from hve_assurance.config import REPO_ROOT

DATASET = REPO_ROOT / "data" / "kyc_poc"


@pytest.fixture(scope="session")
def dataset():
    return DATASET


@pytest.fixture(scope="session")
def ground_truth():
    return json.loads((DATASET / "ground_truth.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def brd_doc():
    from hve_assurance.ingest.brd_parser import parse_brd

    return parse_brd(DATASET / "brd" / "KYC_BRD_v1.md", DATASET)
