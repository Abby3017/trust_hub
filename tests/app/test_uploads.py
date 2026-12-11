import pytest

from conftest import ROOT
from gate.demo import preview_upload, similar_upload, submit_upload
from gate.errors import IntakeError

UPLOADS = ROOT / "demo_uploads"


def package(name: str) -> dict[str, bytes]:
    return {p.name: p.read_bytes() for p in (UPLOADS / name).iterdir() if p.is_file()}


def regions(decision):
    return {r: decision.region_status(r) for r in decision.regions}


def test_each_package_is_owned_by_priya_omar_or_david():
    owners = {d.name: preview_upload(package(d.name)).owner for d in sorted(UPLOADS.iterdir()) if d.is_dir()}
    assert owners == {"1-good-skill-omar": "omar.k", "2-good-workflow-omar": "omar.k", "3-bad-python-ravi": "ravi.p", "4-good-typescript-david": "david.c", "5-bad-typescript-priya": "priya.n", "6-hidden-us-database-sofia": "sofia.l", "7-eu-cv-shortlist-omar": "omar.k"}


def test_good_skill_is_tier_0_and_fine_everywhere(parts):
    result = submit_upload(parts[0], package("1-good-skill-omar"))
    assert result.decision.summary() == "Tier 0 (approvable in: US, UK, EU)" and result.decision.findings == []


def test_good_workflow_writes_only_after_an_approval_step(parts):
    result = submit_upload(parts[0], package("2-good-workflow-omar"))
    assert result.decision.summary() == "Tier 2 (approvable in: UK, EU)" and result.decision.findings == []


def test_bad_python_is_blocked_and_fails_the_law_for_what_its_code_really_does(parts):
    service, _, _ = parts
    result = submit_upload(service, package("3-bad-python-ravi"))
    d = result.decision
    assert d.tier.label == "Blocked" and d.block_reason
    assert {f.rule for f in d.findings if f.region is None} == {"secret", "egress-allowlist", "undeclared-write", "undeclared-egress", "ai-personal-data", "ai-purpose-mismatch", "PC-01", "CO-01", "CO-02"}
    assert regions(d) == {"us": "ok", "uk": "blocked", "eu": "blocked"}  # hidden personal data: the declaration said none
    eu01 = next(f for f in d.findings if f.rule == "EU-01")
    assert eu01.triggered_by == "AI-verified code fact @ main.py:7" and eu01.law.ref == "GDPR Art. 44-46"


def test_the_line_the_ai_cites_is_the_roster_read():
    assert 'requests.get("https://hr.northwind.example/api/roster"' in (UPLOADS / "3-bad-python-ravi" / "main.py").read_text().splitlines()[6]


def test_good_typescript_is_clean_and_points_at_the_existing_sharepoint_tool(seeded):
    result = submit_upload(seeded[0], package("4-good-typescript-david"))
    assert result.decision.summary() == "Tier 1 (approvable in: US, UK, EU)" and result.decision.findings == []
    [match] = result.decision.similar
    assert (match.name, match.level) == ("sharepoint-weekly-digest", "related")


def test_similar_upload_records_nothing(seeded):
    service, store, audit = seeded
    before = (len(audit.events()), len(store.all()))
    _, found = similar_upload(service, package("4-good-typescript-david"))
    assert found and (len(audit.events()), len(store.all())) == before


def test_upload_errors_are_clear():
    with pytest.raises(IntakeError, match="missing tool.yaml"):
        preview_upload({"main.py": b"print(1)"})
    with pytest.raises(IntakeError, match="not text"):
        preview_upload({**package("1-good-skill-omar"), "logo.png": bytes([0x89, 0x50, 0xFF, 0xFE])})


def test_an_uploaded_file_name_cannot_escape_the_temporary_folder(tmp_path):
    outside = tmp_path / "escaped.md"
    files = {**package("1-good-skill-omar"), f"../../{outside}": b"x"}
    preview_upload(files)
    assert not outside.exists()
