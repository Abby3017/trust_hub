import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from conftest import DATA, ROOT
from gate.app import build_service
from gate.demo import submit_upload, display_status, finding_counts, load_mock, reset_demo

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
    assert len(result) == 15  # 5 seed tools + 10 submissions


def test_reset_replaces_whatever_was_there(tmp_path):
    db = tmp_path / "d.db"
    reset_demo(DATA, db)
    service, store, _ = build_service(DATA, str(db))
    pending = next(i for i in store.all() if i.manifest.name == "gl-extract-cleaner")
    service.review(pending.id, "approved", "maria.s")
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
    assert {t.label for t in at.tabs} == {"My tools", "Catalogue", "Team value", "Upload a tool"}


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
    reset_demo(DATA, demo_db)
    service, _, _ = build_service(DATA, str(demo_db))
    uploads = DATA.parent / "demo_uploads" / "2-good-workflow-omar"
    name = submit_upload(service, {p.name: p.read_bytes() for p in uploads.iterdir()}).manifest.name
    at = AppTest.from_file(UI, default_timeout=60).run()
    at.sidebar.radio[0].set_value("Manager").run()
    queue = at.selectbox(key="pick-queue")
    queue.select_index(next(n for n, o in enumerate(queue.options) if o.startswith(name))).run()  # priya cannot approve her own gl-extract-cleaner
    next(b for b in at.button if b.key.startswith("approved-")).click().run()
    assert not at.exception and statuses(demo_db)[name] == "Approved"
    next(b for b in at.sidebar.button if b.label == "Reset demo data").click().run()
    assert not at.exception and name not in statuses(demo_db)


def test_a_similar_tool_has_a_link_that_opens_its_page(demo_db):
    at = AppTest.from_file(UI, default_timeout=60).run()
    at.sidebar.radio[0].set_value("Manager").run()  # priya.n: the queue holds gl-extract-cleaner, a likely duplicate of gl-cleaner
    next(b for b in at.button if b.key.startswith("open-queue-")).click().run()
    assert not at.exception
    assert "gl-cleaner" in [s.value for s in at.subheader]  # the dialog shows the similar tool's own page


def test_an_old_demo_database_is_rebuilt_instead_of_crashing(demo_db):
    import sqlite3

    reset_demo(DATA, demo_db)
    conn = sqlite3.connect(demo_db)
    conn.execute("UPDATE submissions SET manifest = json_set(manifest, '$.regions', json('[]'))")  # as stored before regions were mandatory
    conn.commit()
    conn.close()
    at = AppTest.from_file(UI, default_timeout=60).run()
    assert not at.exception and len(statuses(demo_db)) == 15


class FakeUpload:
    """What st.file_uploader returns for one dropped file."""

    def __init__(self, path):
        self.name, self._data = path.name, path.read_bytes()

    def getvalue(self):
        return self._data


def upload_app(monkeypatch, package, who):
    files = [FakeUpload(p) for p in sorted((ROOT / "demo_uploads" / package).iterdir()) if p.is_file()]
    monkeypatch.setattr(st, "file_uploader", lambda *a, **k: files)
    at = AppTest.from_file(UI, default_timeout=60).run()
    at.sidebar.selectbox[0].set_value(who).run()
    return at


def press(at, label_start):
    next(b for b in at.button if b.label.startswith(label_start)).click().run()


def test_priya_and_omar_upload_their_good_tools_and_they_appear_under_their_names(demo_db, monkeypatch):
    for package, name, summary, who in [("1-good-skill-omar", "month-end-close-checklist", "Tier 0", "omar.k"), ("2-good-workflow-omar", "accrual-push-with-approval", "Tier 2", "omar.k")]:
        at = upload_app(monkeypatch, package, who)
        press(at, "2. Submit")
        assert not at.exception
        assert any(summary in m.value and "approvable in" in m.value for m in at.markdown), f"{name} result not shown"
        assert statuses(demo_db)[name] == "In review"


def test_david_uploads_the_bad_python_tool_and_sees_where_the_law_fails(demo_db, monkeypatch):
    at = upload_app(monkeypatch, "3-bad-python-ravi", "ravi.p")
    press(at, "2. Submit")
    assert not at.exception and statuses(demo_db)["staff-cost-exporter"] == "Blocked"
    text = " ".join(m.value for m in at.markdown)
    assert "[EU] Personal data goes to us" in text and "[UK] No lawful basis declared" in text
    assert "Triggered by AI-verified code fact @ main.py:7" in [c.value for c in at.caption]
    assert any("Which law" in e.label for e in at.expander)


def test_david_uploads_the_good_typescript_tool(demo_db, monkeypatch):
    at = upload_app(monkeypatch, "4-good-typescript-david", "david.c")
    press(at, "2. Submit")
    assert not at.exception and statuses(demo_db)["risk-register-reader"] == "In review"


def test_a_tool_can_only_be_uploaded_by_its_owner(demo_db, monkeypatch):
    at = upload_app(monkeypatch, "3-bad-python-ravi", "priya.n")
    assert any("names ravi.p as the owner" in e.value for e in at.error)
    assert not [b for b in at.button if b.label.startswith("2. Submit")]
    assert "staff-cost-exporter" not in statuses(demo_db)


def test_checking_before_pushing_links_to_the_similar_tool(demo_db, monkeypatch):
    at = upload_app(monkeypatch, "4-good-typescript-david", "david.c")
    press(at, "1. Check")
    assert any("already exists" in w.value for w in at.warning)
    next(b for b in at.button if (b.key or "").startswith("open-upload-")).click().run()
    assert not at.exception and "sharepoint-weekly-digest" in [s.value for s in at.subheader]
    assert "risk-register-reader" not in statuses(demo_db)  # checking first saves nothing


def test_every_tool_page_has_a_download_button_and_the_manager_table_shows_failed_checks(demo_db):
    at = AppTest.from_file(UI, default_timeout=60).run()
    at.sidebar.radio[0].set_value("Manager").run()
    assert not at.exception
    assert any(b.proto.label.startswith("Download tool files") for b in at.get("download_button"))
    assert "Failed checks" in at.dataframe[0].value.columns
    assert any("Security rules" in str(v) for v in at.dataframe[0].value["Failed checks"])


def test_the_review_queue_shows_the_compare_agents_read_of_the_similar_tool(demo_db):
    at = AppTest.from_file(UI, default_timeout=60).run()
    at.sidebar.radio[0].set_value("Manager").run()  # priya.n: gl-extract-cleaner is queued, with gl-cleaner as its similar tool
    assert not at.exception
    assert any(m.value == "##### AI comparison (advisory)" for m in at.markdown)
    [box] = [e for e in at.expander if e.label.startswith("gl-cleaner: Same job")]
    assert box.label == "gl-cleaner: Same job → Reuse it" and any("What to do:" in m.value and "gl-cleaner" in m.value for m in box.markdown)


def test_checking_before_pushing_also_shows_the_comparison(demo_db, monkeypatch):
    at = upload_app(monkeypatch, "4-good-typescript-david", "david.c")
    press(at, "1. Check")
    assert not at.exception and any(m.value == "##### AI comparison (advisory)" for m in at.markdown)
    assert any(e.label.startswith("sharepoint-weekly-digest:") for e in at.expander)


def test_the_fix_box_appears_on_a_blocked_tool_and_the_button_shows_the_guidance(demo_db, monkeypatch):
    at = upload_app(monkeypatch, "5-bad-typescript-priya", "priya.n")
    press(at, "2. Submit")
    assert not at.exception and any(m.value == "##### How to fix (AI)" for m in at.markdown)
    next(b for b in at.button if (b.key or "").startswith("advise-")).click().run()
    assert not at.exception
    assert any(c.value == "Guidance only." for c in at.caption)
    assert any(e.label.startswith("F1: ") for e in at.expander) and any("How to fix:" in m.value for e in at.expander for m in e.markdown)


def test_a_clean_tool_has_no_fix_box(demo_db, monkeypatch):
    at = upload_app(monkeypatch, "1-good-skill-omar", "omar.k")
    press(at, "2. Submit")
    assert not at.exception and not any(m.value == "##### How to fix (AI)" for m in at.markdown)


def open_catalogue_tool(at, name):
    pick = at.selectbox(key="pick-catalogue")
    pick.select_index(next(n for n, o in enumerate(pick.options) if o.startswith(name))).run()


def test_a_colleague_likes_a_catalogue_tool_and_takes_it_back(demo_db):
    at = AppTest.from_file(UI, default_timeout=60).run()
    at.sidebar.selectbox[0].set_value("lena.h").run()  # hr; gl-cleaner is maria.s's (analytics) and lena has not liked it
    open_catalogue_tool(at, "gl-cleaner")
    like = next(b for b in at.button if (b.key or "").startswith("like-catalogue-"))
    tool_id = like.key.removeprefix("like-catalogue-")
    assert like.label == "5" and like.proto.type == "secondary" and "lena.h" not in build_service(DATA, str(demo_db))[0].liked_by(tool_id)  # the heart shows the count; empty until you like it
    like.click().run()
    assert not at.exception and "lena.h" in build_service(DATA, str(demo_db))[0].liked_by(tool_id)
    undo = next(b for b in at.button if b.key == like.key)
    assert undo.label == "6" and undo.proto.type == "primary"  # filled once it is yours
    undo.click().run()
    assert "lena.h" not in build_service(DATA, str(demo_db))[0].liked_by(tool_id)


def test_you_see_no_like_button_on_your_own_tool(demo_db):
    at = AppTest.from_file(UI, default_timeout=60).run()
    at.sidebar.selectbox[0].set_value("maria.s").run()
    open_catalogue_tool(at, "gl-cleaner")
    assert not [b for b in at.button if (b.key or "").startswith("like-catalogue-")]
    assert any(":material/favorite: 5]" in m.value for m in at.markdown)  # your own tool shows its likes, as a badge you cannot click


def test_every_builder_sees_a_short_value_but_not_the_manager_detail(demo_db):
    at = AppTest.from_file(UI, default_timeout=60).run()
    labels = {m.label for m in at.metric}
    assert {"Live tools", "Time saved so far", "Worth so far (claimed)", "Likes"} <= labels  # team value tab
    assert not labels & {"Review time saved", "Net value", "Duplicate builds flagged"}  # manager's detail


def test_the_managers_value_tab_counts_likes(demo_db):
    at = AppTest.from_file(UI, default_timeout=60).run()
    at.sidebar.radio[0].set_value("Manager").run()
    assert not at.exception and {m.label: m.value for m in at.metric}["Likes from colleagues"] == "16"


def test_the_heading_of_a_live_tool_carries_time_saved_worth_and_likes(demo_db):
    at = AppTest.from_file(UI, default_timeout=60).run()
    at.sidebar.selectbox[0].set_value("lena.h").run()
    open_catalogue_tool(at, "gl-cleaner")
    line = " ".join(m.value for m in at.markdown)
    assert "h saved]" in line and "so far]" in line and "800 h saved" in line and "CHF 48,000 so far" in line  # 0.5 h x 40 people x 40 weeks, as claimed: on the heading line, with no claim wording
    assert not any("claim" in m.value.lower() for m in at.markdown if "so far]" in m.value or "h saved]" in m.value)


def test_omar_uploads_the_workflow_and_sees_who_was_asked_and_why(demo_db, monkeypatch):
    at = upload_app(monkeypatch, "2-good-workflow-omar", "omar.k")
    press(at, "2. Submit")
    body = " ".join(m.value for m in at.markdown)
    assert not at.exception and "Sign-offs from other teams" in body and "Sent to 3 people" in body
    for desk in ("IT Security", "IT Platform", "Finance Controller"):
        assert f"**{desk}**" in body
    assert body.count("Request sent") == 3 and "oracle-erp-write" in body and "FIN-01" in body  # asked because of the ERP write and the finance policy
    assert any("Mock-up" in c.value for c in at.caption)  # and it says plainly that nothing is really sent


def test_a_tool_waiting_for_sign_off_shows_who_it_waits_for_and_the_ai_reason(demo_db):
    at = AppTest.from_file(UI, default_timeout=60).run()  # priya.n: gl-extract-cleaner is hers, and in review
    pick = at.selectbox(key="pick-mine")
    pick.select_index(next(n for n, o in enumerate(pick.options) if o.startswith("gl-extract-cleaner"))).run()
    body = " ".join(m.value for m in at.markdown)
    assert "maria.s" in body and "Waiting" in body and "AI comparison: same job" in body


def shows_a_result(at):
    return any("Result for the tool you just submitted" in m.value for m in at.markdown)


def test_the_result_of_an_upload_does_not_follow_a_change_of_person(demo_db, monkeypatch):
    at = upload_app(monkeypatch, "2-good-workflow-omar", "omar.k")
    press(at, "2. Submit")
    assert shows_a_result(at) and "submitted" in at.session_state
    at.sidebar.selectbox[0].set_value("priya.n").run()
    assert not at.exception and not shows_a_result(at) and "submitted" not in at.session_state
    assert at.header[0].value == "My tools: priya.n"
    at.sidebar.selectbox[0].set_value("omar.k").run()  # and not when coming back either
    assert not shows_a_result(at)
    assert "accrual-push-with-approval" in statuses(demo_db)  # what Omar submitted is still saved, under his name


def test_the_result_of_an_upload_does_not_follow_a_change_of_role(demo_db, monkeypatch):
    at = upload_app(monkeypatch, "2-good-workflow-omar", "omar.k")
    press(at, "2. Submit")
    assert shows_a_result(at)
    at.sidebar.radio[0].set_value("Manager").run()
    assert not at.exception and at.header[0].value.startswith("My team:") and "submitted" not in at.session_state
    at.sidebar.radio[0].set_value("Builder").run()
    assert not at.exception and not shows_a_result(at)


def test_a_comparison_made_before_pushing_does_not_follow_a_change_of_person(demo_db, monkeypatch):
    at = upload_app(monkeypatch, "4-good-typescript-david", "david.c")
    press(at, "1. Check for similar tools first")
    assert "checked" in at.session_state
    at.sidebar.selectbox[0].set_value("priya.n").run()
    assert not at.exception and "checked" not in at.session_state


def test_every_person_gets_a_new_empty_upload_box(demo_db):
    at = AppTest.from_file(UI, default_timeout=60).run()
    first = at.get("file_uploader")[0].key
    at.sidebar.selectbox[0].set_value("omar.k").run()
    assert at.get("file_uploader")[0].key != first


REAL_UPLOADER = st.file_uploader  # before any test swaps it for a fake


def guidance_shown(at):
    return any(c.value == "Guidance only." for c in at.caption)


def fix_button(at):
    return next((b for b in at.button if (b.key or "").startswith("advise-")), None)


def pick(at, key, name):
    box = at.selectbox(key=key)
    box.select_index(next(n for n, o in enumerate(box.options) if o.startswith(name))).run()


def priya_asks_how_to_fix(demo_db, monkeypatch):
    """Priya uploads her blocked tool and presses the button. Returns nothing: what she asked is now stored, as it was before."""
    at = upload_app(monkeypatch, "5-bad-typescript-priya", "priya.n")
    press(at, "2. Submit")
    fix_button(at).click().run()
    assert guidance_shown(at)


def test_guidance_one_person_asked_for_is_not_shown_to_the_next_session(demo_db, monkeypatch):
    priya_asks_how_to_fix(demo_db, monkeypatch)
    monkeypatch.setattr(st, "file_uploader", REAL_UPLOADER)  # a fresh session of the app, with its own screen
    at = AppTest.from_file(UI, default_timeout=60).run()  # priya.n again, another browser tab
    pick(at, "pick-mine", "journal-auto-poster")
    assert not guidance_shown(at) and fix_button(at) is not None  # the answer exists, but it is not on this screen until the button is pressed
    fix_button(at).click().run()
    assert not at.exception and guidance_shown(at)


def test_guidance_is_forgotten_when_another_tool_is_opened(demo_db, monkeypatch):
    priya_asks_how_to_fix(demo_db, monkeypatch)
    monkeypatch.setattr(st, "file_uploader", REAL_UPLOADER)
    at = AppTest.from_file(UI, default_timeout=60).run()
    pick(at, "pick-mine", "journal-auto-poster")
    fix_button(at).click().run()
    assert guidance_shown(at)
    pick(at, "pick-mine", "vendor-payment-ageing")  # another tool
    pick(at, "pick-mine", "journal-auto-poster")  # and back
    assert not guidance_shown(at) and fix_button(at) is not None


def test_guidance_is_forgotten_when_the_person_or_role_changes(demo_db, monkeypatch):
    priya_asks_how_to_fix(demo_db, monkeypatch)
    monkeypatch.setattr(st, "file_uploader", REAL_UPLOADER)
    at = AppTest.from_file(UI, default_timeout=60).run()
    pick(at, "pick-mine", "journal-auto-poster")
    fix_button(at).click().run()
    assert guidance_shown(at)
    at.sidebar.selectbox[0].set_value("omar.k").run()
    at.sidebar.selectbox[0].set_value("priya.n").run()
    pick(at, "pick-mine", "journal-auto-poster")
    assert not guidance_shown(at)


def test_a_reviewer_in_the_queue_is_not_given_the_fix_guide(demo_db, monkeypatch):
    priya_asks_how_to_fix(demo_db, monkeypatch)  # her blocked tool now waits in the finance queue, with findings
    monkeypatch.setattr(st, "file_uploader", REAL_UPLOADER)
    at = AppTest.from_file(UI, default_timeout=60).run()
    at.sidebar.radio[0].set_value("Manager").run()
    pick(at, "pick-queue", "journal-auto-poster")
    assert not at.exception and any(m.value.startswith("**F1**") for m in at.markdown)  # the findings are there
    assert not any(m.value == "##### How to fix (AI)" for m in at.markdown) and fix_button(at) is None and not guidance_shown(at)


def test_the_browser_app_is_offline_unless_it_is_asked_to_go_live(demo_db, monkeypatch):
    import gate.agents.runner as runners
    import gate.llm_review as reviews

    seen = []
    real_reviewer, real_runner = reviews.make_reviewer, runners.make_runner
    monkeypatch.setattr(reviews, "make_reviewer", lambda *a, **k: (seen.append(("review", k.get("offline"))), real_reviewer(*a, **k))[1])
    monkeypatch.setattr(runners, "make_runner", lambda *a, **k: (seen.append(("agents", k.get("offline"))), real_runner(*a, **k))[1])
    at = AppTest.from_file(UI, default_timeout=60).run()
    assert not at.exception and seen == [("review", True), ("agents", True)]  # no key is needed, and none is used
    seen.clear()
    monkeypatch.setenv("GATE_UI_LIVE", "1")
    st.cache_resource.clear()
    at = AppTest.from_file(UI, default_timeout=60).run()
    assert not at.exception and seen == [("review", False), ("agents", False)]  # with no key it still runs: the answers come from the cache, then the built-in ones
