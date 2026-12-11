import pytest
import yaml
from pydantic import ValidationError

from conftest import DATA
from gate.code_rules import CODE_CHECKS
from gate.regions import CHECKS, RegionPack, load_packs, verify_sources

PACKS = load_packs(DATA)


@pytest.mark.parametrize("pack", PACKS.values(), ids=lambda p: p.region)
def test_every_rule_names_its_provision_requirement_and_source(pack):
    ids = [c.id for c in pack.checks]
    assert len(ids) == len(set(ids)) and all(i.startswith(pack.region.upper() + "-") for i in ids)
    for c in pack.checks:
        assert c.kind in CHECKS or c.kind in CODE_CHECKS, f"{c.id} uses an unknown check kind"
        assert all([c.ref, c.provision, c.requirement, c.marker]) and c.url.startswith("https://")


def test_a_pack_cannot_be_marked_approved_without_a_named_reviewer():
    raw = yaml.safe_load((DATA / "policy-packs" / "eu-gdpr.yaml").read_text()) | {"status": "approved"}
    with pytest.raises(ValidationError, match="without reviewed_by"):
        RegionPack.model_validate(raw)
    RegionPack.model_validate(raw | {"reviewed_by": "dpo", "reviewed_on": "2026-12-01"})


def test_source_check_passes_when_every_page_has_its_marker():
    pack = PACKS["eu"]
    pages = {c.url: f"... {c.marker} ..." for c in pack.checks}
    assert verify_sources(pack, pages.__getitem__) == []


def test_source_check_reports_a_missing_marker_and_an_unreachable_page():
    pack = PACKS["eu"]
    pages = {c.url: f"... {c.marker} ..." for c in pack.checks}
    pages[pack.checks[0].url] = "the page was reorganised"
    del pages[pack.checks[1].url]
    problems = verify_sources(pack, pages.__getitem__)
    assert len(problems) == 2 and problems[0].startswith("EU-01: ") and problems[1].startswith("EU-02: could not load")
