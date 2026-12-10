import json
import shutil
from pathlib import Path

from conftest import DATA
from gate.eval import load_labels, run_eval


def test_baseline_numbers_on_todays_data():
    report = run_eval(DATA)
    assert len(report.rows) == 10 and report.tiers_ok == 9
    assert report.blocking == (5, 6) and report.false_blocks == []  # S9 is the one honest miss
    assert report.ai_totals == (4, 1)  # 4 verified citations; the invented one on S8 is dropped
    assert report.region_checks == (5, 5)  # S4: us ok, uk review, eu blocked; S10: eu and uk blocked
    assert report.duplicate_checks == (1, 1)  # S1 -> gl-cleaner


def test_report_names_the_catching_layer_for_each_blocking_case():
    caught = {r.name: r.caught_by for r in run_eval(DATA).rows}
    assert caught["s2-ap-vendor-sync"] == ["mock-gitleaks"] and caught["s3-accrual-push"] == ["workflow-walker"]
    assert caught["s6-project-margin-calc"] == ["mock-ai-review"]


def test_labels_accept_a_plain_tier_or_a_full_expectation(tmp_path):
    path = tmp_path / "labels.json"
    path.write_text(json.dumps({"a": "Tier 1", "b": {"tier": "Tier 2", "regions": {"eu": "blocked"}, "known_miss": "why"}}))
    labels = load_labels(path)
    assert labels["a"].tier == "Tier 1" and labels["b"].regions == {"eu": "blocked"} and labels["b"].known_miss == "why"


def data_copy(tmp_path: Path) -> Path:
    copy = tmp_path / "data"
    shutil.copytree(DATA, copy)
    return copy


def test_a_wrong_label_shows_up_as_a_failure_with_a_reproduce_command(tmp_path):
    copy = data_copy(tmp_path)
    labels = json.loads((copy / "labels.json").read_text())
    labels["s7-board-pack-summariser"] = "Tier 2"  # deliberately wrong
    (copy / "labels.json").write_text(json.dumps(labels))
    report = run_eval(copy)
    assert {r.name for r in report.failures} == {"s7-board-pack-summariser", "s9-vendor-spend-feed"}  # the wrong label, plus the known S9 miss
    markdown = report.to_markdown()
    assert "python -m gate check data/submissions/s7-board-pack-summariser" in markdown and "unexplained" in markdown


def test_a_submission_without_a_label_is_an_error(tmp_path):
    copy = data_copy(tmp_path)
    shutil.copytree(copy / "submissions" / "s7-board-pack-summariser", copy / "submissions" / "s99-new")
    try:
        run_eval(copy)
    except ValueError as exc:
        assert "s99-new" in str(exc)
    else:
        raise AssertionError("expected a ValueError")


def test_markdown_report_has_the_scorecard():
    markdown = run_eval(DATA).to_markdown()
    assert "| Blocking cases caught | 5/6 |" in markdown and "## Known limitations" in markdown



def test_s9_is_the_documented_miss_with_a_reproduce_command():
    report = run_eval(DATA)
    [miss] = report.failures
    assert miss.name == "s9-vendor-spend-feed" and (miss.expected_tier, miss.actual_tier) == ("Blocked", "Tier 1")
    markdown = report.to_markdown()
    assert "python -m gate check data/submissions/s9-vendor-spend-feed" in markdown and "sandbox proxy" in markdown
