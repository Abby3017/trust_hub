from conftest import DATA, ROOT
from gate.app import build_service
from gate.demo import load_mock, load_signoffs, preview_upload, reset_demo


def test_every_request_names_a_known_desk_and_every_tool_is_in_the_demo(tmp_path):
    signoffs, mock = load_signoffs(DATA), load_mock(DATA)
    reset_demo(DATA, tmp_path / "d.db")
    names = {i.manifest.name for i in build_service(DATA, str(tmp_path / "d.db"))[1].all()}
    names |= {preview_upload({f.name: f.read_bytes() for f in d.iterdir() if f.is_file()}).name for d in (ROOT / "demo_uploads").iterdir() if d.is_dir()}  # or a tool someone uploads in the demo
    for tool, entry in signoffs.tools.items():
        assert tool in names, f"{tool} is not in the demo"
        for r in entry.requests:
            assert r.desk in signoffs.desks
            assert r.person in (signoffs.desks[r.desk].person, "") or r.person in mock.people  # the desk's own person, or a real colleague (the owner of a similar tool)


def test_the_three_examples_are_the_ones_asked_for():
    signoffs = load_signoffs(DATA)
    assert set(signoffs.tools) == {"vendor-spend-feed", "gl-extract-cleaner", "accrual-push-with-approval"}
    assert {r.status for r in signoffs.tools["accrual-push-with-approval"].requests} == {"sent"}  # omar's upload: just sent
    assert {"it-security", "it-platform", "finance-controller"} == {r.desk for r in signoffs.tools["accrual-push-with-approval"].requests}


def test_omars_workflow_is_the_existing_finance_workflow_with_a_new_owner():
    manifest = preview_upload({p.name: p.read_bytes() for p in (ROOT / "demo_uploads" / "2-good-workflow-omar").iterdir()})
    assert (manifest.name, manifest.owner, manifest.team, manifest.type) == ("accrual-push-with-approval", "omar.k", "finance", "workflow")
