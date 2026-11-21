import json

import pytest

from conftest import DATA, SUBMISSIONS

LABELS = json.loads((DATA / "labels.json").read_text())


@pytest.mark.parametrize("name,expected", LABELS.items())
def test_tier_matches_label(parts, name, expected):
    service, _, _ = parts
    assert service.check(SUBMISSIONS / name).decision.tier.label == expected
