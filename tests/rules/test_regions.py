import shutil

import pytest

from conftest import DATA, SUBMISSIONS, make_manifest
from gate.errors import ReviewError
from gate.models import Decision
from gate.regions import evaluate_regions, load_packs


@pytest.fixture
def packs():
    return load_packs(DATA)


def outcome(packs, **over) -> Decision:
    m = make_manifest(**over)
    return Decision(findings=evaluate_regions(m, packs), regions=m.regions)


def rules(d: Decision, region: str) -> set[str]:
    return {f.rule for f in d.findings if f.region == region}


def privacy(**over):
    base = dict(data_location="eu", lawful_basis="contract", retention_days=30)
    return {"personal_data": True, "regions": ["eu", "uk"], "privacy": {**base, **over}}


def test_same_tool_gets_different_answers_in_eu_and_uk(parts):
    service, _, _ = parts
    d = service.check(SUBMISSIONS / "s4-timesheet-anomaly").decision
    assert d.region_status("eu") == "blocked" and rules(d, "eu") == {"EU-01", "EU-04"}  # IDTA is not an EU mechanism; Art. 22
    assert d.region_status("uk") == "review" and rules(d, "uk") == {"UK-04"}  # safeguards, not a ban, without special-category data


def test_a_finding_says_which_provision_failed_and_what_it_requires(parts):
    service, _, _ = parts
    d = service.check(SUBMISSIONS / "s4-timesheet-anomaly").decision
    eu01 = next(f for f in d.findings if f.rule == "EU-01")
    assert eu01.law.ref == "GDPR Art. 44-46"
    assert eu01.law.provision.startswith("Chapter V") and "adequacy decision" in eu01.law.requirement
    assert eu01.law.url == "https://gdpr-info.eu/art-44-gdpr/"
    assert eu01.law.pack_status == "draft"  # shown so nobody mistakes it for a signed-off rule


def test_uk_blocks_automated_decisions_on_special_category_data(packs):
    d = outcome(packs, **privacy(data_location="uk", categories=["health"], dpia_ref="DPIA-1", automated_decision=True))
    assert d.region_status("uk") == "blocked"
    uk04 = next(f for f in d.findings if f.rule == "UK-04")
    assert uk04.default_severity.label == "Medium" and uk04.severity.label == "High"


def test_special_category_data_needs_a_dpia(packs):
    d = outcome(packs, **privacy(categories=["health"]))
    assert rules(d, "eu") == {"EU-03"} and "UK-03" in rules(d, "uk")


def test_personal_data_may_move_between_eu_and_uk_without_a_mechanism(packs):
    d = outcome(packs, **privacy(data_location="uk"))
    assert d.region_status("eu") == d.region_status("uk") == "ok"


def test_llm_endpoint_counts_as_a_transfer(packs):
    assert rules(outcome(packs, llm={"used": True, "endpoint_region": "us"}, **privacy()), "eu") == {"EU-01"}


def test_missing_declarations_are_flagged(packs):
    d = outcome(packs, personal_data=True, regions=["eu"])
    assert rules(d, "eu") == {"EU-01", "EU-02", "EU-05"} and d.region_status("eu") == "blocked"


def test_region_without_a_pack_is_not_silently_approved(packs):
    assert outcome(packs, regions=["jp"]).region_status("jp") == "review"


def test_a_tool_with_no_personal_data_is_ok_in_every_region_it_names(packs):
    d = outcome(packs, regions=["us", "uk", "eu"])
    assert d.findings == [] and [d.region_status(r) for r in d.regions] == ["ok", "ok", "ok"]


def test_tool_blocked_in_every_region_cannot_be_approved(parts, tmp_path):
    service, _, _ = parts
    folder = tmp_path / "eu-only"
    shutil.copytree(SUBMISSIONS / "s4-timesheet-anomaly", folder)
    manifest = folder / "tool.yaml"
    manifest.write_text(manifest.read_text().replace("regions: [us, eu, uk]", "regions: [eu]"))
    result = service.check(folder)
    with pytest.raises(ReviewError, match="every region"):
        service.review(result.id, "approved", "maria.s")


def test_tool_blocked_in_one_region_can_still_be_approved_for_the_other(parts):
    service, store, _ = parts
    result = service.check(SUBMISSIONS / "s4-timesheet-anomaly")
    service.review(result.id, "approved", "maria.s", "EU AI Act result reviewed")
    assert [i.manifest.name for i in store.catalogue()] == ["timesheet-anomaly"]


def test_checked_event_records_findings_and_region_outcome(parts):
    service, _, audit = parts
    result = service.check(SUBMISSIONS / "s4-timesheet-anomaly")
    payload = next(e for e in audit.events(result.id) if e["event"] == "checked")["payload"]
    assert payload["regions"] == {"us": "ok", "eu": "blocked", "uk": "review"}
    assert [(f["id"], f["rule"], f["severity"], f["region"]) for f in payload["findings"]] == [
        ("F1", "ai-automated-decision", "Medium", None),
        ("F2", "EU-01", "High", "eu"),
        ("F3", "EU-04", "High", "eu"),
        ("F4", "UK-04", "Medium", "uk"),
    ]
