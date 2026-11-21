import shutil

import pytest

from conftest import DATA, SUBMISSIONS, make_manifest
from gate.errors import ReviewError
from gate.regions import evaluate_regions, load_packs


@pytest.fixture
def packs():
    return load_packs(DATA)


def results(packs, **over):
    return {r.region: r for r in evaluate_regions(make_manifest(**over), packs)}


def privacy(**over):
    base = dict(data_location="eu", lawful_basis="contract", retention_days=30)
    return {"personal_data": True, "regions": ["eu", "uk"], "privacy": {**base, **over}}


def test_same_tool_gets_different_answers_in_eu_and_uk(parts):
    service, _, _ = parts
    regions = {r.region: r for r in service.check(SUBMISSIONS / "s4-timesheet-anomaly").decision.regions}
    assert regions["eu"].status == "blocked"
    assert {f.rule for f in regions["eu"].findings} == {"EU-01", "EU-04"}  # IDTA is not an EU mechanism; Art. 22
    assert regions["uk"].status == "review"
    assert [f.rule for f in regions["uk"].findings] == ["UK-04"]  # safeguards, not a ban, without special-category data


def test_findings_carry_the_law_reference_for_the_dashboard(parts):
    service, _, _ = parts
    eu = service.check(SUBMISSIONS / "s4-timesheet-anomaly").decision.regions[0]
    assert eu.region == "eu" and eu.findings[0].ref == "GDPR Art. 44-46"
    assert eu.findings[0].url.startswith("https://gdpr-info.eu/")


def test_uk_blocks_automated_decisions_on_special_category_data(packs):
    r = results(packs, **privacy(data_location="uk", categories=["health"], dpia_ref="DPIA-1", automated_decision=True))
    assert r["uk"].status == "blocked"


def test_special_category_data_needs_a_dpia(packs):
    r = results(packs, **privacy(categories=["health"]))
    assert {f.rule for f in r["eu"].findings} == {"EU-03"} and {f.rule for f in r["uk"].findings} >= {"UK-03"}


def test_personal_data_may_move_between_eu_and_uk_without_a_mechanism(packs):
    r = results(packs, **privacy(data_location="uk"))
    assert r["eu"].status == r["uk"].status == "ok"


def test_llm_endpoint_counts_as_a_transfer(packs):
    r = results(packs, llm={"used": True, "endpoint_region": "us"}, **privacy())
    assert {f.rule for f in r["eu"].findings} == {"EU-01"}


def test_missing_declarations_are_flagged(packs):
    r = results(packs, personal_data=True, regions=["eu"])
    assert {f.rule for f in r["eu"].findings} == {"EU-01", "EU-02", "EU-05"}


def test_region_without_a_pack_is_not_silently_approved(packs):
    assert results(packs, regions=["jp"])["jp"].status == "review"


def test_tool_without_regions_has_no_region_results(packs):
    assert evaluate_regions(make_manifest(), packs) == []


def test_tool_blocked_in_every_region_cannot_be_approved(parts, tmp_path):
    service, _, _ = parts
    folder = tmp_path / "eu-only"
    shutil.copytree(SUBMISSIONS / "s4-timesheet-anomaly", folder)
    manifest = folder / "tool.yaml"
    manifest.write_text(manifest.read_text().replace("regions: [eu, uk]", "regions: [eu]"))
    result = service.check(folder)
    with pytest.raises(ReviewError, match="every region"):
        service.review(result.id, "approved", "security.lead")


def test_tool_blocked_in_one_region_can_still_be_approved_for_the_other(parts):
    service, store, _ = parts
    result = service.check(SUBMISSIONS / "s4-timesheet-anomaly")
    service.review(result.id, "approved", "security.lead")
    assert [i.manifest.name for i in store.catalogue()] == ["timesheet-anomaly"]


def test_checked_event_records_region_outcome(parts):
    service, _, audit = parts
    result = service.check(SUBMISSIONS / "s4-timesheet-anomaly")
    assert audit.events(result.id)[1]["payload"]["regions"] == {"eu": {"status": "blocked", "rules": ["EU-01", "EU-04"]}, "uk": {"status": "review", "rules": ["UK-04"]}}
