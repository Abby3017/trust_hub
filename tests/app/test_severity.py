import pytest

from conftest import SUBMISSIONS
from gate.errors import ReviewError
from gate.models import Severity


def test_findings_start_at_the_rules_default_severity_and_are_numbered(parts):
    service, _, _ = parts
    d = service.check(SUBMISSIONS / "s5-cost-report-emailer").decision
    assert [(f.id, f.rule, f.severity.label) for f in d.findings] == [("F1", "egress-allowlist", "High"), ("F2", "undeclared-egress", "Medium")]


def test_reviewer_can_lower_a_severity_and_the_tool_becomes_approvable(parts):
    service, store, audit = parts
    result = service.check(SUBMISSIONS / "s5-cost-report-emailer")
    assert result.decision.tier.label == "Blocked"
    decision = service.set_severity(result.id, "F1", Severity.LOW, "maria.s", "pastebin is allowed for public reports")
    assert decision.tier.label == "Tier 0"
    service.review(result.id, "approved", "maria.s")
    assert [i.manifest.name for i in store.catalogue()] == ["cost-report-emailer"]
    event = next(e for e in audit.events(result.id) if e["event"] == "severity_changed")
    assert (event["payload"]["from"], event["payload"]["to"]) == ("High", "Low")
    assert event["payload"]["reviewer"] == "maria.s" and "pastebin" in event["payload"]["reason"]


def test_the_change_is_remembered_with_the_original_default(parts):
    service, store, _ = parts
    result = service.check(SUBMISSIONS / "s5-cost-report-emailer")
    service.set_severity(result.id, "F1", Severity.INFO, "maria.s", "ignore")
    f1 = store.get(result.id).decision.findings[0]
    assert (f1.severity, f1.default_severity) == (Severity.INFO, Severity.HIGH)


def test_raising_a_severity_can_block_a_tool(parts):
    service, _, _ = parts
    result = service.check(SUBMISSIONS / "s5-cost-report-emailer")
    service.set_severity(result.id, "F1", Severity.LOW, "maria.s", "fine")
    assert service.set_severity(result.id, "F2", Severity.BLOCKER, "maria.s", "exfiltration risk").tier.label == "Blocked"


def test_lowering_region_findings_clears_the_region(parts):
    service, _, _ = parts
    result = service.check(SUBMISSIONS / "s4-timesheet-anomaly")
    service.set_severity(result.id, "F2", Severity.LOW, "maria.s", "SCCs signed, recorded elsewhere")
    decision = service.set_severity(result.id, "F3", Severity.LOW, "maria.s", "a human signs off in practice")
    assert decision.region_status("eu") == "review"  # lowering law findings does not answer the EU AI Act question
    service.review(result.id, "approved", "maria.s", "AI Act: checked the use with HR")
    assert service._store.get(result.id).decision.region_status("eu") == "ok"  # the sign-off does


@pytest.mark.parametrize("finding,reason,message", [("F9", "x", "no finding F9"), ("F1", "  ", "reason is required")])
def test_bad_severity_changes_are_refused(parts, finding, reason, message):
    service, _, _ = parts
    result = service.check(SUBMISSIONS / "s5-cost-report-emailer")
    with pytest.raises(ReviewError, match=message):
        service.set_severity(result.id, finding, Severity.LOW, "maria.s", reason)


def test_severity_cannot_change_after_review(parts):
    service, _, _ = parts
    result = service.check(SUBMISSIONS / "s7-board-pack-summariser")
    service.review(result.id, "approved", "maria.s")
    with pytest.raises(ReviewError, match="already approved"):
        service.set_severity(result.id, "F1", Severity.LOW, "maria.s", "x")
