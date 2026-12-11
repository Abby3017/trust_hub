from conftest import DATA, SUBMISSIONS
from gate.ai_review import MockAiReviewer
from gate.app import build_service
from gate.models import AiFinding


def regions(decision):
    return {r: decision.region_status(r) for r in decision.regions}


def test_s4_is_ok_in_the_us_review_in_the_uk_and_blocked_in_the_eu(parts):
    service, _, _ = parts
    d = service.check(SUBMISSIONS / "s4-timesheet-anomaly").decision
    assert regions(d) == {"us": "ok", "uk": "review", "eu": "blocked"}
    assert d.summary() == "Tier 2 (approvable in: US · review: UK · blocked in: EU)"


def test_eu_04_is_caused_by_the_ai_verified_code_line_not_the_declaration(parts):
    service, _, _ = parts
    d = service.check(SUBMISSIONS / "s4-timesheet-anomaly").decision
    by_rule = {f.rule: f for f in d.findings if f.region}
    assert by_rule["EU-04"].triggered_by == "AI-verified code fact @ main.py:18"
    assert by_rule["UK-04"].triggered_by == "AI-verified code fact @ main.py:18"
    assert by_rule["EU-01"].triggered_by is None  # the declaration alone already fails the transfer check


def test_the_cited_line_really_sends_the_email():
    line = (SUBMISSIONS / "s4-timesheet-anomaly" / "main.py").read_text().splitlines()[17]
    assert "sendmail" in line and "managers[" in line


def test_the_override_is_audit_logged(parts):
    service, _, audit = parts
    result = service.check(SUBMISSIONS / "s4-timesheet-anomaly")
    [event] = [e for e in audit.events(result.id) if e["event"] == "fact_overridden"]
    assert event["payload"]["field"] == "privacy.automated_decision" and event["payload"]["location"] == "main.py:18"


def test_without_the_ai_layer_the_declaration_stands():
    service, _, _ = build_service(DATA, ":memory:", ai_review=False)
    d = service.check(SUBMISSIONS / "s4-timesheet-anomaly").decision
    assert regions(d) == {"us": "ok", "uk": "ok", "eu": "blocked"}
    assert {f.rule for f in d.findings if f.region == "eu"} == {"EU-01"}


def test_a_dropped_citation_never_changes_a_decision():
    invented_quote = AiFinding(kind="automated_decision", severity="medium", claim="c", actual="a", citation={"location": "main.py:3", "quote": 'smtp.send_to_everyone("this is not in the tool")'})
    wrong_quote = AiFinding(kind="automated_decision", severity="medium", claim="c", actual="a", citation={"location": "main.py:18", "quote": "this text is not on that line"})
    for bad in (invented_quote, wrong_quote):
        service, _, audit = build_service(DATA, ":memory:", reviewer=MockAiReviewer({"timesheet-anomaly": [bad]}))
        result = service.check(SUBMISSIONS / "s4-timesheet-anomaly")
        assert result.ai.verified == 0 and result.ai.dropped == 1
        assert regions(result.decision) == {"us": "ok", "uk": "ok", "eu": "blocked"}
        assert {f.rule for f in result.decision.findings if f.region == "eu"} == {"EU-01"}
        assert not [e for e in audit.events(result.id) if e["event"] == "fact_overridden"]


def test_summary_names_the_regions_unless_the_tool_is_blocked(parts):
    service, _, _ = parts
    assert service.check(SUBMISSIONS / "s1-finance-gl-cleaner").decision.summary() == "Tier 1 (approvable in: UK, EU)"
    assert service.check(SUBMISSIONS / "s2-ap-vendor-sync").decision.summary() == "Blocked"


def test_a_real_quote_at_the_wrong_line_still_drives_the_override_and_names_the_real_line():
    """The live model quoted the email line correctly but numbered it wrongly. The fact is real, so it counts, at its real location."""
    off = AiFinding(kind="automated_decision", severity="medium", claim="c", actual="a", citation={"location": "main.py:17", "quote": 'mail.sendmail("timesheets@northwind.example", managers[t["person_id"]]'})
    service, _, _ = build_service(DATA, ":memory:", reviewer=MockAiReviewer({"timesheet-anomaly": [off]}))
    result = service.check(SUBMISSIONS / "s4-timesheet-anomaly")
    assert (result.ai.verified, result.ai.corrected, result.ai.dropped) == (1, 1, 0)
    eu04 = next(f for f in result.decision.findings if f.rule == "EU-04")
    assert eu04.triggered_by == "AI-verified code fact @ main.py:18" and regions(result.decision)["eu"] == "blocked"
