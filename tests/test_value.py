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


# --- the upload: inputs, the rewritten tool.yaml, the audit event

import yaml

from gate.demo import preview_upload, with_value
from gate.app import build_service
from conftest import ROOT, SUBMISSIONS
from test_demo import demo_db, press, upload_app  # noqa: F401

YAML = b"name: t\ntype: skill\nowner: priya.n\nteam: finance\npurpose: p  # keep this comment\ndata_class: public\nregions: [uk]\n"


def test_writing_a_claim_into_the_upload_keeps_the_other_fields_and_it_validates():
    v = Value(hours_saved_per_week=3, users=5, hourly_rate_chf=65)
    out = with_value({"tool.yaml": YAML, "SKILL.md": b"x"}, v, None)
    assert out["SKILL.md"] == b"x" and yaml.safe_load(out["tool.yaml"])["value"] == {"hours_saved_per_week": 3.0, "users": 5, "hourly_rate_chf": 65.0}
    assert preview_upload(out).value == v and preview_upload(out).purpose == "p"


def test_the_upload_is_left_byte_for_byte_alone_when_the_claim_did_not_change():
    files = {"tool.yaml": YAML}
    assert with_value(files, None, None) is files
    v = Value(hours_saved_per_week=1, users=1)
    assert with_value(files, v, v) is files and b"keep this comment" in files["tool.yaml"]


def test_taking_the_claim_out_removes_it_from_the_file():
    v = Value(hours_saved_per_week=2, users=3)
    withv = with_value({"tool.yaml": YAML, "SKILL.md": b"x"}, v, None)
    assert preview_upload(with_value(withv, None, v)).value is None


def test_a_check_records_the_declared_claim_and_a_tool_without_one_records_nothing(tmp_path):
    service, store, audit = build_service(DATA, ":memory:")
    claimed = tmp_path / "claimed"
    claimed.mkdir()
    (claimed / "SKILL.md").write_text("# s\nSummarise.\n")
    (claimed / "tool.yaml").write_bytes(with_value({"tool.yaml": YAML}, Value(hours_saved_per_week=3, users=5), None)["tool.yaml"])
    sid = service.check(claimed).id
    event = next(e for e in audit.events(sid) if e["event"] == "value_declared")["payload"]
    assert event == {"tool": "t", "hours_saved_per_week": 3.0, "users": 5, "hourly_rate_chf": 60.0}
    assert store.get(sid).manifest.value == Value(hours_saved_per_week=3, users=5, hourly_rate_chf=60)
    plain = service.check(SUBMISSIONS / "s2-ap-vendor-sync").id
    assert not [e for e in audit.events(plain) if e["event"] == "value_declared"]


def test_the_upload_tab_previews_the_yearly_saving_and_submits_the_claim(demo_db, monkeypatch):
    at = upload_app(monkeypatch, "1-good-skill-priya", "priya.n")
    assert any("No saving declared" in c.value for c in at.caption)
    at.number_input(key=next(n.key for n in at.number_input if n.key.startswith("value-hours-"))).set_value(3.0).run()
    at.number_input(key=next(n.key for n in at.number_input if n.key.startswith("value-users-"))).set_value(5).run()
    assert any("CHF 46,800 a year" in i.value for i in at.info)  # 3 h x 5 people x 52 weeks x CHF 60
    press(at, "2. Submit")
    assert not at.exception
    _, store, _ = build_service(DATA, str(demo_db))
    saved = next(i for i in store.all() if i.manifest.name == "month-end-close-checklist")
    assert saved.manifest.value == Value(hours_saved_per_week=3, users=5, hourly_rate_chf=60)



# --- the service, the CLI and the dashboard

from streamlit.testing.v1 import AppTest

from gate.agents.models import AgentCall
from gate.cli import main
from gate.demo import load_mock, reset_demo, usage_from
from gate.errors import GateError

UI = ROOT / "src" / "gate" / "ui.py"


def demo_report(tmp_path):
    db = tmp_path / "demo.db"
    reset_demo(DATA, db)
    service, store, audit = build_service(DATA, str(db))
    return service, store, audit, service.value(usage_from(load_mock(DATA)))


def test_the_demo_report_matches_a_hand_calculation_for_one_sample_tool(tmp_path):
    *_, report = demo_report(tmp_path)
    gl = next(t for t in report.tools if t.name == "gl-cleaner")
    assert gl.yearly_chf == 0.5 * 40 * 52 * 60 == 62_400  # 0.5 h x 40 people x 52 weeks x CHF 60
    assert gl.weeks_live == 40 and gl.hours_to_date == 800 and gl.builder_chf_to_date == 48_000 and gl.runs_30d == 412
    assert report.total.tools_checked == 14 and report.total.tools_live == 7 and report.total.claims == 8


def test_the_service_reads_approval_dates_ai_cost_and_usage(tmp_path):
    service, store, audit, _ = demo_report(tmp_path)
    anomaly = next(i for i in store.all() if i.manifest.name == "timesheet-anomaly")
    service._agents.log.record(AgentCall(submission_id=anomaly.id, agent="compare", model="m", prompt_version="v", source="live", cost_usd=1.0))
    row = next(t for t in service.value(usage_from(load_mock(DATA))).tools if t.name == "timesheet-anomaly")
    assert row.ai_cost_chf == pytest.approx(0.8) and row.weeks_live == 3  # the sample weeks win over the approval date, which is just now
    no_sample = next(t for t in service.value({}).tools if t.name == "timesheet-anomaly")
    assert no_sample.weeks_live < 0.01  # approved a moment ago: nothing saved yet, honestly


def test_a_service_with_no_assumptions_says_so(tmp_path):
    service, _, _ = build_service(DATA, ":memory:")
    service._assumptions = None
    with pytest.raises(GateError, match="value assumptions"):
        service.value()


def test_the_cli_prints_the_value_and_writes_the_csv(tmp_path, capsys):
    db = tmp_path / "demo.db"
    reset_demo(DATA, db)
    out_csv = tmp_path / "v.csv"
    main(["--data", str(DATA), "--db", str(db), "--log-file", str(tmp_path / "g.log"), "--offline", "value", "--per-month", "10", "--csv", str(out_csv)])
    out = capsys.readouterr().out
    assert "Tools checked 14, live 7, with a claim 8" in out and "Saved by users to date:" in out and "Review time saved:" in out and "5 blocked, 1 with a secret caught" in out
    assert "What if 10 tools are submitted every month" in out and "- analytics:" in out
    rows = list(csv.DictReader(out_csv.open()))
    assert len(rows) == 14 and rows[0]["name"] == "gl-cleaner"  # best first


def test_the_manager_value_tab_shows_the_numbers_the_download_and_the_what_if(demo_db):
    at = AppTest.from_file(UI, default_timeout=60).run()
    at.sidebar.radio[0].set_value("Manager").run()
    assert not at.exception
    labels = {m.label: m.value for m in at.metric}
    assert labels["Hours saved by users"] == "1,802 h" and labels["Tools checked"] == "14" and labels["Live"] == "7" and labels["Blocked by the gate"] == "5" and labels["Secrets caught"] == "1"
    assert labels["Net value"].startswith("CHF 112")
    assert any(m.value == "##### By team" or "By team" in m.value for m in at.markdown) or any(h.value == "By team" for h in at.subheader)
    assert any(e.label == "How this is calculated, and what is assumed" for e in at.expander)
    assert any("placeholders" in m.value for e in at.expander for m in e.markdown)  # the page says what is assumed
    before = {m.label: m.value for m in at.metric}["Yearly run-rate after 12 months"]
    at.slider[0].set_value(50).run()
    after = {m.label: m.value for m in at.metric}["Yearly run-rate after 12 months"]
    assert after != before and not at.exception  # 50 tools a month is more than 10
