import csv
import io
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from conftest import DATA, make_manifest
from gate.intake import load_submission
from gate.llm_review import build_messages
from gate.models import Decision, Finding, SimilarVerdict, Value
from gate.store import StoredSubmission
from gate.value import Assumptions, ReviewStep, GateMinutes, Usage, build_report, load_assumptions, project, review_saving, tools_csv

A = Assumptions(
    rates_chf_per_hour={"builder": 60, "manager": 85, "security": 95, "legal": 95},
    manual_review_minutes={
        "security": ReviewStep(minutes=60, who="security"),
        "law_and_privacy": ReviewStep(minutes=45, who="legal"),
        "policy": ReviewStep(minutes=30, who="manager"),
        "duplicate_search": ReviewStep(minutes=20, who="manager"),
        "triage": ReviewStep(minutes=30, who="manager"),
    },
    with_gate_minutes=GateMinutes(base=10, per_finding_to_read=5, who="manager"),
    duplicate_build_hours=16,
    usd_to_chf=0.8,
)
MANUAL_CHF = 60 / 60 * 95 + 45 / 60 * 95 + 30 / 60 * 85 + 20 / 60 * 85 + 30 / 60 * 85  # 279.5833: what a manual review costs
TODAY = datetime(2026, 3, 12, tzinfo=timezone.utc)
APPROVED = "2026-01-01T00:00:00+00:00"  # 70 days = 10 weeks before TODAY


def finding(rule="x", severity=2, **kw):
    return Finding(rule=rule, severity=severity, message="m", **kw)


def item(sid, status, findings=(), compare=(), **manifest):
    return StoredSubmission(id=sid, manifest=make_manifest(name=f"tool-{sid}", **manifest), decision=Decision(findings=list(findings), compare=list(compare)), status=status, created_at="2026-01-01T00:00:00+00:00", files={})


VALUE = {"hours_saved_per_week": 3, "users": 5, "hourly_rate_chf": 60}


def test_a_claim_needs_a_rate_of_at_least_50_and_sensible_hours_and_users():
    assert Value(hours_saved_per_week=2, users=3).hourly_rate_chf == 60  # the default
    for bad in ({"hourly_rate_chf": 49}, {"hours_saved_per_week": 41}, {"hours_saved_per_week": -1}, {"users": 0}, {"bonus": 1}):
        with pytest.raises(ValidationError):
            Value(**{"hours_saved_per_week": 2, "users": 3, **bad})


def test_a_manifest_without_a_claim_is_still_valid_and_the_sample_tools_load():
    assert make_manifest().value is None
    assert load_submission(DATA / "submissions" / "s1-finance-gl-cleaner").manifest.name == "gl-extract-cleaner"


def test_the_claim_is_not_sent_to_the_ai_and_does_not_change_its_cache_key():
    sub = load_submission(DATA / "submissions" / "s1-finance-gl-cleaner")
    with_claim = sub.model_copy(update={"manifest": sub.manifest.model_copy(update={"value": Value(hours_saved_per_week=9, users=99, hourly_rate_chf=80)})})
    assert build_messages(with_claim) == build_messages(sub) and "hours_saved" not in build_messages(with_claim)[1]["content"] and '"value"' not in build_messages(sub)[1]["content"]


def test_the_review_saving_is_the_manual_review_minus_the_time_a_person_still_spends():
    two_to_read = item("a", "approved", [finding(severity=2), finding(severity=3), finding(severity=1)])  # Low is not read
    minutes, chf = review_saving(two_to_read, A)
    assert minutes == 185 - (10 + 5 * 2) and chf == pytest.approx(MANUAL_CHF - 20 / 60 * 85)  # 251.25
    assert chf == pytest.approx(251.25)
    assert review_saving(item("b", "approved"), A) == (175, pytest.approx(MANUAL_CHF - 10 / 60 * 85))


def test_the_review_saving_never_goes_below_zero():
    swamped = item("c", "pending", [finding(severity=3) for _ in range(60)])  # 10 + 5 x 60 = 310 minutes, more than the manual review
    assert review_saving(swamped, A) == (0, 0)


def test_a_live_tool_saves_hours_times_users_times_weeks_times_the_rate():
    a = item("a", "approved", [finding(), finding(), finding(severity=1)], value=VALUE)
    r = build_report([a], A, usage={"tool-a": Usage(runs_30d=400)}, approved_at={"a": APPROVED}, ai_cost_usd={"a": 0.5}, today=TODAY)
    t = r.tools[0]
    assert t.yearly_chf == 3 * 5 * 52 * 60 == 46_800 and t.weeks_live == pytest.approx(10) and t.hours_to_date == pytest.approx(150) and t.builder_chf_to_date == pytest.approx(9_000)
    assert t.ai_cost_chf == pytest.approx(0.40) and t.runs_30d == 400
    assert t.net_chf == pytest.approx(9_000 + 251.25 - 0.40)


def test_sample_live_weeks_override_the_weeks_since_approval():
    a = item("a", "approved", value=VALUE)
    t = build_report([a], A, usage={"tool-a": Usage(live_weeks=4)}, approved_at={"a": APPROVED}, today=TODAY).tools[0]
    assert t.weeks_live == 4 and t.hours_to_date == 60


def test_only_an_approved_tool_saves_its_users_time():
    for status in ("pending", "rejected"):
        t = build_report([item("a", status, value=VALUE)], A, approved_at={"a": APPROVED}, today=TODAY).tools[0]
        assert t.claimed and t.yearly_chf == 46_800 and t.hours_to_date == 0 and t.builder_chf_to_date == 0
    assert build_report([item("a", "pending", value=VALUE)], A, today=TODAY).total.yearly_run_rate_chf == 0  # not counted until it is live


def test_a_tool_with_no_claim_still_counts_the_review_time_it_saved():
    t = build_report([item("a", "approved")], A, today=TODAY).tools[0]
    assert not t.claimed and t.builder_chf_to_date == 0 and t.review_saved_chf == pytest.approx(MANUAL_CHF - 10 / 60 * 85)


def test_a_duplicate_is_counted_once_when_the_agent_says_reuse_and_the_tool_was_not_approved():
    reuse = SimilarVerdict(name="gl-cleaner", verdict="same-job", recommendation="reuse")
    partial = SimilarVerdict(name="other", verdict="partial-overlap", recommendation="extend")
    flagged = item("a", "rejected", compare=[reuse, reuse])
    assert (flagged.manifest.value, build_report([flagged], A).tools[0].duplicate_chf) == (None, 16 * 60)  # 16 build hours at the builder rate; twice in the list is still once
    assert build_report([item("b", "pending", compare=[reuse], value={**VALUE, "hourly_rate_chf": 80})], A).tools[0].duplicate_chf == 16 * 80
    assert build_report([item("c", "approved", compare=[reuse])], A).tools[0].duplicate_chf == 0  # it went live anyway: nothing was avoided
    assert build_report([item("d", "pending", compare=[partial])], A).tools[0].duplicate_chf == 0


def test_blocked_tools_and_caught_secrets_are_counted_not_priced():
    blocked = item("a", "rejected", [finding("secret", severity=4), finding(severity=3)])
    t = build_report([blocked, item("b", "approved")], A).total
    assert (t.blocked, t.secrets_caught, t.tools_checked, t.tools_live) == (1, 1, 2, 1)


def test_the_totals_are_the_sum_of_the_rows_and_of_the_teams():
    items = [item("a", "approved", [finding()], value=VALUE, team="finance"), item("b", "approved", value={"hours_saved_per_week": 1, "users": 10}, team="hr"), item("c", "pending", [finding(), finding()], team="finance")]
    r = build_report(items, A, usage={"tool-a": Usage(live_weeks=10), "tool-b": Usage(live_weeks=2)}, today=TODAY)
    rows = {  # total field -> how to read it from a row
        "hours_saved_to_date": lambda x: x.hours_to_date,
        "builder_chf_to_date": lambda x: x.builder_chf_to_date,
        "review_hours_saved": lambda x: x.review_minutes_saved / 60,
        "review_chf_saved": lambda x: x.review_saved_chf,
        "net_chf": lambda x: x.net_chf,
    }
    for field, read in rows.items():
        assert getattr(r.total, field) == pytest.approx(sum(read(x) for x in r.tools)) == pytest.approx(sum(getattr(team, field) for team in r.by_team.values()))
    assert r.total.hours_saved_to_date == 15 * 10 + 10 * 2 and set(r.by_team) == {"finance", "hr"}


def test_the_projection_is_the_run_rate_if_the_same_mix_keeps_arriving():
    items = [item("a", "approved", [finding(), finding()], value=VALUE), item("b", "pending"), item("c", "rejected", [finding(), finding()])]
    r = build_report(items, A, today=TODAY)
    p = project(r, 2)
    review_avg = (251.25 + (MANUAL_CHF - 10 / 60 * 85) + 251.25) / 3
    assert p.approval_rate == 0.5 and p.tools_in_a_year == 24 and p.average_yearly_chf_per_live_tool == 46_800
    assert p.run_rate_chf == pytest.approx(24 * (0.5 * 46_800 + review_avg))
    assert project(build_report([], A), 5).run_rate_chf == 0


def test_the_csv_has_one_row_per_tool_best_first():
    r = build_report([item("a", "approved", value=VALUE), item("b", "pending")], A, usage={"tool-a": Usage(live_weeks=10)}, today=TODAY)
    rows = list(csv.DictReader(io.StringIO(tools_csv(r))))
    assert [x["name"] for x in rows] == ["tool-a", "tool-b"] and rows[0]["builder_chf_to_date"] == "9000.0" and rows[0]["claimed"] == "True"


def test_the_assumptions_file_loads_and_matches_the_plan():
    a = load_assumptions(DATA)
    assert a.manual_minutes == 185 and a.rate("builder") == 60 and a.duplicate_build_hours == 16 and a.with_gate_minutes.per_finding_to_read == 5
