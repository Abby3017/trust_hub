from pathlib import Path

import pytest

from gate.app import build_service
from gate.models import Manifest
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


def make_manifest(**over) -> Manifest:
    base = dict(name="t", type="skill", owner="priya.n", team="finance", purpose="p", data_class="public", regions=["uk"])
    return Manifest(**{**base, **over})


@pytest.fixture
def seeded(parts):
    """(service, store, audit) with the 5-tool seed catalogue already approved."""
    parts[0].seed(DATA / "catalogue_seed")
    return parts


@pytest.fixture(autouse=True)
def _no_real_keys(monkeypatch, tmp_path):
    """Tests never use real keys or a real Langfuse, whatever is in the developer's .env. The CLI loads .env but does not override a variable that is already set, so blank values win."""
    for name in ("OPENAI_API_KEY", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"):
        monkeypatch.setenv(name, "")
    monkeypatch.setenv("GATE_CACHE_DIR", str(tmp_path / "ai-cache"))  # never read a developer's cached live answers
