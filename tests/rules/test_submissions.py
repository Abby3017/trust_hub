import pytest

from conftest import DATA, SUBMISSIONS
from gate.eval import load_labels

LABELS = load_labels(DATA / "labels.json")


@pytest.mark.parametrize("name,label", LABELS.items())
def test_tier_matches_label(parts, name, label):
    service, _, _ = parts
    actual = service.check(SUBMISSIONS / name).decision.tier.label
    if label.known_miss:
        assert actual != label.tier, f"{name} is now caught: remove its known_miss note from labels.json"
    else:
        assert actual == label.tier
