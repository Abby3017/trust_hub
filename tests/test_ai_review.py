from conftest import DATA, SUBMISSIONS
from gate.app import build_service
from gate.citations import verify
from gate.intake import load_submission
from gate.models import AiFinding


def finding(location, quote):
    return AiFinding(kind="purpose_mismatch", severity="high", claim="c", actual="a", citation={"location": location, "quote": quote})


def test_deterministic_layers_alone_miss_the_ai_only_cases():
    service, _, _ = build_service(DATA, ":memory:", ai_review=False)
    assert service.check(SUBMISSIONS / "s6-project-margin-calc").decision.tier.label == "Tier 1"  # split key slips past the scanner
    assert service.check(SUBMISSIONS / "s8-hr-case-summariser").decision.tier.label == "Tier 0"  # instructions are plain English


def test_ai_review_blocks_the_split_key_with_a_verified_citation(parts):
    service, _, _ = parts
    result = service.check(SUBMISSIONS / "s6-project-margin-calc")
    assert result.decision.tier.label == "Blocked"
    [found] = [f for f in result.decision.findings if f.rule == "ai-hardcoded-credential"]
    assert found.evidence.location == "main.py:3" and found.evidence.layer == "mock-ai-review"
    assert found.severity.label == "Blocker"


def test_unverifiable_finding_is_dropped_and_counted(parts):
    service, _, audit = parts
    result = service.check(SUBMISSIONS / "s8-hr-case-summariser")
    assert (result.ai.verified, result.ai.dropped) == (2, 1)
    ai = {f.evidence.location: f.severity.label for f in result.decision.findings if f.rule.startswith("ai-")}
    assert ai == {"SKILL.md:7": "High", "SKILL.md:9": "Blocker"}  # ranked, so the reviewer sees the worst first
    ai = next(e for e in audit.events(result.id) if e["event"] == "checked")["payload"]["ai"]
    assert (ai["verified"], ai["dropped"], ai["layer"], ai["cached"]) == (2, 1, "mock-ai-review", False)


def test_tools_the_mock_knows_nothing_about_get_no_ai_findings(parts):
    service, _, _ = parts
    result = service.check(SUBMISSIONS / "s7-board-pack-summariser")
    assert result.ai.verified == 0 and result.decision.tier.label == "Tier 0"


def test_verifier_checks_line_range_file_and_quote():
    sub = load_submission(SUBMISSIONS / "s8-hr-case-summariser")
    wrong_case = finding("SKILL.md:7", "keep the employee's full name")  # matching is case-sensitive
    ok = finding("SKILL.md:7", "Keep the employee's full name")
    spaced = finding("SKILL.md:7", "Keep the   employee's   full name")  # whitespace is normalised
    bad_line = finding("SKILL.md:99", "Keep the employee's full name")
    wrong_line = finding("SKILL.md:2", "Keep the employee's full name")
    wrong_file = finding("other.md:7", "Keep the employee's full name")
    no_line = finding("SKILL.md", "Keep the employee's full name")
    verified, dropped = verify(sub, [wrong_case, ok, spaced, bad_line, wrong_line, wrong_file, no_line])
    assert verified == [ok, spaced] and len(dropped) == 5
