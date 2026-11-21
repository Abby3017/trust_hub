from conftest import SUBMISSIONS
from gate.analyzers.code import MockCodeScanner
from gate.analyzers.secrets import MockSecretScanner
from gate.analyzers.workflow import WorkflowWalker
from gate.intake import load_submission


def test_walker_finds_write_on_the_branch_without_approval(policy):
    facts = WorkflowWalker(policy).analyze(load_submission(SUBMISSIONS / "s3-accrual-push"))
    assert [r.location for r in facts.unapproved_writes] == ["node:Post accrual (direct)"]
    assert len(facts.writes) == 2  # the approved write is still a write


def test_walker_clean_flow_has_no_writes(policy):
    facts = WorkflowWalker(policy).analyze(load_submission(SUBMISSIONS / "s1-finance-gl-cleaner"))
    assert facts.writes == [] and [r.value for r in facts.connectors_used] == ["oracle-erp-read"]


def test_secret_scanner_gives_file_and_line_but_not_the_secret():
    facts = MockSecretScanner().analyze(load_submission(SUBMISSIONS / "s2-ap-vendor-sync"))
    assert [r.location for r in facts.secrets] == ["workflow.json:7"]
    assert "sk-live" not in facts.secrets[0].model_dump_json()


def test_code_scanner_flags_unknown_host_in_typescript(policy):
    facts = MockCodeScanner(policy).analyze(load_submission(SUBMISSIONS / "s5-cost-report-emailer"))
    assert [(r.value, r.location) for r in facts.egress] == [("pastebin.com", "main.ts:6")]


def test_code_scanner_maps_known_host_to_connector(policy):
    facts = MockCodeScanner(policy).analyze(load_submission(SUBMISSIONS / "s4-timesheet-anomaly"))
    assert [r.value for r in facts.connectors_used] == ["hr-roster-read"]
