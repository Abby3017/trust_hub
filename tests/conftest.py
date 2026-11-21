from pathlib import Path

import pytest

from gate.app import build_service
from gate.policy import load_policy

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
SUBMISSIONS = DATA / "submissions"


@pytest.fixture
def policy():
    return load_policy(DATA)


@pytest.fixture
def parts():
    return build_service(DATA, ":memory:")  # (service, store, audit)
