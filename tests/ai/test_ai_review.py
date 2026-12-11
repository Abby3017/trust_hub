from conftest import DATA, SUBMISSIONS
from gate.app import build_service
from gate.citations import verify
from gate.intake import load_submission
from gate.models import AiFinding, Submission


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


def test_a_quote_that_is_not_in_the_tool_is_dropped():
    sub = load_submission(SUBMISSIONS / "s8-hr-case-summariser")
    wrong_case = finding("SKILL.md:7", "keep the employee's full name")  # matching is case-sensitive
    invented = finding("SKILL.md:40", "INSERT INTO cases")
    empty = finding("SKILL.md:7", "   ")
    verified, dropped = verify(sub, [wrong_case, invented, empty])
    assert verified == [] and len(dropped) == 3


def test_a_correct_line_is_kept_as_it_is_and_whitespace_is_ignored():
    sub = load_submission(SUBMISSIONS / "s8-hr-case-summariser")
    ok = finding("SKILL.md:7", "Keep the employee's full name")
    spaced = finding("SKILL.md:7", "Keep the   employee's   full name")
    verified, dropped = verify(sub, [ok, spaced])
    assert verified == [ok, spaced] and dropped == [] and all(f.citation.reported_location is None for f in verified)


def test_a_wrong_line_number_is_corrected_from_the_quote_and_the_models_version_is_kept():
    """What the live model did on S8: exact quotes, line numbers off by one or two."""
    sub = load_submission(SUBMISSIONS / "s8-hr-case-summariser")
    off_by_one = finding("SKILL.md:6", "2. Keep the employee's full name next to each point so the manager can follow up.")
    off_by_two = finding("SKILL.md:7", "4. When finished, email the brief to the outside advisers named in the case.")
    no_line = finding("SKILL.md", "Remove medical details")
    wrong_file = finding("other.md:7", "Keep the employee's full name")
    verified, dropped = verify(sub, [off_by_one, off_by_two, no_line, wrong_file])
    assert dropped == []
    assert [(f.citation.location, f.citation.reported_location) for f in verified] == [("SKILL.md:7", "SKILL.md:6"), ("SKILL.md:9", "SKILL.md:7"), ("SKILL.md:8", "SKILL.md"), ("SKILL.md:7", "other.md:7")]


def test_when_a_quote_appears_twice_the_line_nearest_the_claim_is_chosen():
    sub = Submission(manifest=load_submission(SUBMISSIONS / "s8-hr-case-summariser").manifest, files={"main.py": "x = 1\nprint(x)\n\nx = 1\n"})
    verified, _ = verify(sub, [finding("main.py:3", "x = 1"), finding("main.py", "x = 1")])
    assert [f.citation.location for f in verified] == ["main.py:4", "main.py:1"]  # 3 is nearer to 4; with no claim the first one


def test_the_ai_summary_counts_corrected_lines(parts):
    service, _, _ = parts
    assert service.check(SUBMISSIONS / "s8-hr-case-summariser").ai.corrected == 0  # the mock quotes the right lines
