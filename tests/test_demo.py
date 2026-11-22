import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from conftest import DATA, ROOT
from gate.app import build_service
from gate.demo import display_status, finding_counts, load_mock, reset_demo

UI = str(ROOT / "src" / "gate" / "ui.py")


@pytest.fixture
def demo_db(tmp_path, monkeypatch):
    db = tmp_path / "demo.db"
    monkeypatch.setenv("GATE_DEMO_DB", str(db))
    st.cache_resource.clear()
    st.cache_data.clear()
    return db


def statuses(db):
    _, store, _ = build_service(DATA, str(db))
    return {i.manifest.name: display_status(i) for i in store.all()}


def test_reset_builds_the_scripted_state(tmp_path):
    result = reset_demo(DATA, tmp_path / "d.db")
    assert result["gl-cleaner"] == "Approved" and result["timesheet-anomaly"] == "Approved"
    assert result["gl-extract-cleaner"] == "In review" and result["vendor-spend-feed"] == "In review"
    assert result["ap-vendor-sync"] == "Blocked" and result["cost-report-emailer"] == "Rejected"
    assert len(result) == 14  # 5 seed tools + 9 submissions


def test_reset_replaces_whatever_was_there(tmp_path):
    db = tmp_path / "d.db"
    reset_demo(DATA, db)
    service, store, _ = build_service(DATA, str(db))
    pending = next(i for i in store.all() if i.manifest.name == "gl-extract-cleaner")
    service.review(pending.id, "approved", "x")
    assert statuses(db)["gl-extract-cleaner"] == "Approved"
    reset_demo(DATA, db)
    assert statuses(db)["gl-extract-cleaner"] == "In review"


def test_sample_data_matches_the_tools_and_people_in_the_database(tmp_path):
    mock = load_mock(DATA)
    reset_demo(DATA, tmp_path / "x.db")
    _, store, _ = build_service(DATA, str(tmp_path / "x.db"))
    names = {i.manifest.name for i in store.all()}
    assert set(mock.activity) <= names, "activity listed for a tool that does not exist"
    assert {i.manifest.owner for i in store.all()} <= set(mock.people), "an owner has no entry in mock_activity.json"
    assert {i.manifest.team for i in store.all()} <= {p.team for p in mock.people.values()}
    for team in {p.team for p in mock.people.values()}:
        assert sum(p.team == team and p.role == "manager" for p in mock.people.values()) == 1, f"{team} needs exactly one manager"


def test_finding_counts_read_in_severity_order(parts):
    service, _, _ = parts
    from conftest import SUBMISSIONS
    assert finding_counts(service.check(SUBMISSIONS / "s5-cost-report-emailer").decision) == "1 High · 1 Medium"
    assert finding_counts(service.check(SUBMISSIONS / "s7-board-pack-summariser").decision) == "none"


def test_builder_view_opens_with_that_persons_tools(demo_db):
    at = AppTest.from_file(UI, default_timeout=60).run()
    assert not at.exception and at.header[0].value.startswith("My tools: ")
    assert {t.label for t in at.tabs} == {"My tools", "Catalogue", "Check before pushing"}


def test_sample_numbers_are_labelled_as_sample_data(demo_db):
    at = AppTest.from_file(UI, default_timeout=60).run()
    assert all("sample data" in m.label for m in at.metric if m.label.startswith(("Forks", "Runs, 30")))


def test_the_fork_button_says_it_is_not_implemented(demo_db):
    at = AppTest.from_file(UI, default_timeout=60).run()
    next(b for b in at.button if b.key.startswith("fork-")).click().run()
    assert not at.exception and any("not implemented in this prototype" in i.value for i in at.info)


def test_manager_view_shows_the_team_and_a_review_queue(demo_db):
    at = AppTest.from_file(UI, default_timeout=60).run()
    at.sidebar.radio[0].set_value("Manager").run()
    assert not at.exception and at.header[0].value == "My team: finance"
    assert {m.label: m.value for m in at.metric}["Awaiting review"] == "1"  # gl-extract-cleaner


def test_manager_approves_and_the_reset_button_restores_the_demo(demo_db):
    at = AppTest.from_file(UI, default_timeout=60).run()
    at.sidebar.radio[0].set_value("Manager").run()
    next(b for b in at.button if b.key.startswith("approved-")).click().run()
    assert not at.exception and statuses(demo_db)["gl-extract-cleaner"] == "Approved"
    next(b for b in at.sidebar.button if b.label == "Reset demo data").click().run()
    assert not at.exception and statuses(demo_db)["gl-extract-cleaner"] == "In review"
