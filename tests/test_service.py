import pytest

from conftest import SUBMISSIONS
from gate.errors import ReviewError


def test_check_records_submitted_then_checked_with_layer_timings(parts):
    service, _, audit = parts
    result = service.check(SUBMISSIONS / "s1-finance-gl-cleaner")
    events = audit.events(result.id)
    assert [e["event"] for e in events] == ["submitted", "value_declared", "tags_verified", "destinations_found", "checked"]  # S1 declares what it saves
    checked = events[4]["payload"]
    assert checked["tier"] == "Tier 1" and checked["total_ms"] >= 0
    assert {layer["layer"] for layer in checked["layers"]} == {"mock-gitleaks", "workflow-walker", "mock-ai-review"}


def test_approve_puts_tool_in_catalogue_and_logs_review(parts):
    service, store, audit = parts
    result = service.check(SUBMISSIONS / "s4-timesheet-anomaly")
    assert store.catalogue() == []
    service.review(result.id, "approved", "security.lead", "ok")
    assert [i.manifest.name for i in store.catalogue()] == ["timesheet-anomaly"]
    assert audit.events(result.id)[-1]["payload"]["reviewer"] == "security.lead"


def test_blocked_tool_cannot_be_approved(parts):
    service, store, _ = parts
    result = service.check(SUBMISSIONS / "s2-ap-vendor-sync")
    with pytest.raises(ReviewError, match="Blocked"):
        service.review(result.id, "approved", "security.lead")
    assert store.catalogue() == []


def test_cannot_review_twice(parts):
    service, _, _ = parts
    result = service.check(SUBMISSIONS / "s7-board-pack-summariser")
    service.review(result.id, "rejected", "security.lead")
    with pytest.raises(ReviewError, match="already rejected"):
        service.review(result.id, "approved", "security.lead")
