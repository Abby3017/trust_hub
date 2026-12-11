import pytest
import yaml
from pydantic import ValidationError

from conftest import DATA, ROOT, make_manifest
from gate.cli import main
from gate.demo import submit_upload
from gate.models import Decision, Facts, Finding, Ref, Severity
from gate.team_policy import CHECKS, PolicyPack, applicable, evaluate_policies, load_policies

PACKS = load_policies(DATA)
UPLOADS = ROOT / "demo_uploads"


def package(name):
    return {p.name: p.read_bytes() for p in (UPLOADS / name).iterdir() if p.is_file()}


def rules(manifest, facts=None):
    return {f.rule for f in evaluate_policies(manifest, facts or Facts(), PACKS)}


def test_there_is_a_company_policy_and_policies_for_finance_and_project_controls_only():
    assert set(PACKS) == {"company", "finance", "project-controls"}


@pytest.mark.parametrize("pack", PACKS.values(), ids=lambda p: p.scope)
def test_every_policy_rule_names_its_source_and_what_it_requires(pack):
    ids = [c.id for c in pack.checks]
    assert len(ids) == len(set(ids))
    for c in pack.checks:
        assert c.kind in CHECKS and c.source and c.requirement and c.title


def test_a_policy_cannot_be_marked_approved_without_a_named_reviewer():
    raw = yaml.safe_load((DATA / "team-policies" / "finance.yaml").read_text()) | {"status": "approved"}
    with pytest.raises(ValidationError, match="without reviewed_by"):
        PolicyPack.model_validate(raw)


def test_the_company_policy_applies_to_everyone_a_team_policy_only_to_its_team():
    names = lambda team: [p.name for p in applicable(team, PACKS)]  # noqa: E731
    assert names("finance") == ["Company data policy", "Finance team policy"]
    assert names("project-controls") == ["Company data policy", "Project controls team policy"]
    assert names("hr") == names("analytics") == ["Company data policy"]  # no team policy yet


def test_company_policy_personal_data_must_be_confidential_or_restricted():
    assert rules(make_manifest(team="hr", personal_data=True, data_class="internal")) == {"CO-01"}
    assert rules(make_manifest(team="hr", personal_data=True, data_class="confidential")) == set()


def test_finance_erp_writes_must_be_confidential_or_restricted():
    assert rules(make_manifest(team="finance", writes=["oracle-erp-write"], data_class="internal")) == {"FIN-01"}
    assert rules(make_manifest(team="finance", writes=["oracle-erp-write"], data_class="confidential")) == set()
    assert rules(make_manifest(team="analytics", writes=["oracle-erp-write"], data_class="internal")) == set()  # not a finance tool


def test_finance_data_may_only_go_to_an_ai_model_in_the_uk_or_eu():
    assert rules(make_manifest(team="finance", llm={"used": True, "endpoint_region": "us"})) == {"FIN-02"}
    assert rules(make_manifest(team="finance", llm={"used": True})) == {"FIN-02"}  # region not declared
    assert rules(make_manifest(team="finance", llm={"used": True, "endpoint_region": "uk"})) == set()
    assert rules(make_manifest(team="finance")) == set()


def test_project_controls_tools_may_not_write_even_when_only_the_code_shows_it():
    write = Ref(value="sql-write", location="main.py:9", layer="x")
    assert rules(make_manifest(team="project-controls"), Facts(writes=[write])) == {"PC-01", "CO-02"}  # also not an approved write process
    assert rules(make_manifest(team="project-controls", writes=["oracle-erp-write"], data_class="confidential")) == {"PC-01"}
    assert rules(make_manifest(team="analytics"), Facts(writes=[write])) == {"CO-02"}  # the company rule applies, but PC-01 is only for project controls


def test_good_uploads_pass_all_four_checks_and_name_the_policies_used(parts):
    for name, team_policy in [("1-good-skill-omar", "Finance team policy"), ("2-good-workflow-omar", "Finance team policy"), ("4-good-typescript-david", "Project controls team policy")]:
        checks = submit_upload(parts[0], package(name)).decision.checks()
        assert [c.status for c in checks] == ["Passed"] * 4 + ["Not applicable"], name
        assert f"Company data policy, {team_policy}" in checks[3].detail


def test_the_bad_python_tool_fails_all_four_and_the_company_rule_comes_from_the_ai_verified_line(parts):
    d = submit_upload(parts[0], package("3-bad-python-ravi")).decision
    assert [(c.name, c.status) for c in d.checks()] == [("Security rules", "Failed"), ("AI review", "Failed"), ("Country law", "Failed"), ("Company and team policy", "Failed"), ("EU AI Act", "Not applicable")]
    by_rule = {f.rule: f for f in d.findings if f.check == "policy"}
    assert set(by_rule) == {"PC-01", "CO-01", "CO-02"}
    assert by_rule["CO-01"].triggered_by == "AI-verified code fact @ main.py:7" and by_rule["PC-01"].triggered_by is None
    assert by_rule["PC-01"].policy.source == "Project Controls Handbook, section 4 (mock)" and by_rule["PC-01"].severity is Severity.HIGH


def finding(check, severity):
    return Finding(check=check, rule="x", severity=severity, message="m")


def test_a_check_with_no_findings_is_still_reported_as_passed():
    assert [(c.name, c.status) for c in Decision(ai_layer="mock-ai-review").checks()] == [("Security rules", "Passed"), ("AI review", "Passed"), ("Country law", "Passed"), ("Company and team policy", "Passed"), ("EU AI Act", "Not run")]


def test_failed_means_medium_or_above_and_minor_notes_still_pass():
    d = Decision(ai_layer="m", findings=[finding("security", Severity.MEDIUM), finding("law", Severity.LOW)])
    by_key = {c.key: c for c in d.checks()}
    assert (by_key["security"].status, by_key["security"].detail) == ("Failed", "1 Medium")
    assert (by_key["law"].status, by_key["law"].detail) == ("Passed", "1 Low (minor)")


def test_the_ai_check_says_not_run_when_the_review_was_off():
    assert next(c for c in Decision().checks() if c.key == "ai").status == "Not run"


def test_the_checks_are_in_the_audit_event(parts):
    service, _, audit = parts
    result = submit_upload(service, package("1-good-skill-omar"))
    payload = next(e for e in audit.events(result.id) if e["event"] == "checked")["payload"]
    assert payload["checks"] == {"Security rules": "Passed", "AI review": "Passed", "Country law": "Passed", "Company and team policy": "Passed", "EU AI Act": "Not applicable"}


def test_the_cli_lists_the_four_checks_and_no_longer_says_most_severe_first(tmp_path, capsys):
    main(["--data", str(DATA), "--db", ":memory:", "--log-file", str(tmp_path / "g.log"), "--offline", "check", str(UPLOADS / "3-bad-python-ravi")])
    out = capsys.readouterr().out
    for line in ["1. Security rules: Failed", "2. AI review: Failed", "3. Country law: Failed", "4. Company and team policy: Failed"]:
        assert line in out
    assert "most severe first" not in out and "Breaks Project controls team policy" in out


def test_writes_must_go_through_an_approved_process():
    approved = Ref(value="oracle-erp-write", location="node:Post", layer="x")
    direct = Ref(value="sql-write", location="main.py:9", layer="x")
    assert rules(make_manifest(team="hr", writes=["oracle-erp-write"], data_class="confidential"), Facts(writes=[approved])) == set()
    assert rules(make_manifest(team="hr"), Facts(writes=[direct])) == {"CO-02"}  # a direct database write, whatever the team
    assert rules(make_manifest(team="hr", writes=["some-other-api"], data_class="confidential")) == {"CO-02"}  # declared, but not an approved process


def test_the_write_message_names_what_was_used_and_what_is_allowed():
    [f] = evaluate_policies(make_manifest(team="hr", writes=["erp-journal-table"]), Facts(writes=[Ref(value="sql-write", location="m:1", layer="x")]), PACKS)
    assert f.message == "Writes via erp-journal-table, sql-write, which are not approved write processes (allowed: oracle-erp-write)"


def test_priyas_bad_tool_passes_security_and_ai_but_the_policy_check_catches_three_breaches(parts):
    d = submit_upload(parts[0], package("5-bad-typescript-priya")).decision
    assert [(c.name, c.status) for c in d.checks()] == [("Security rules", "Passed"), ("AI review", "Passed"), ("Country law", "Passed"), ("Company and team policy", "Failed"), ("EU AI Act", "Not applicable")]
    assert {f.rule for f in d.findings} == {"CO-02", "FIN-01", "FIN-02"}
    assert d.tier.label == "Blocked" and d.block_reason
    assert "3 High" in d.checks()[3].detail
