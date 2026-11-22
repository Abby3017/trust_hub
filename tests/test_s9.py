from conftest import DATA, SUBMISSIONS
from gate.app import build_service
from gate.llm_review import CachedReviewer, LlmFinding, OpenAIReviewer
from gate.ai_review import MockAiReviewer
from test_llm_review import FakeClient

S9 = SUBMISSIONS / "s9-vendor-spend-feed"


def test_the_static_layers_and_the_mock_review_miss_s9(parts):
    service, _, _ = parts
    result = service.check(S9)
    assert result.decision.tier.label == "Tier 1" and result.decision.findings == []


def test_the_url_is_built_from_variables_which_is_why_the_scanner_cannot_see_it():
    line = (S9 / "main.ts").read_text().splitlines()[6]
    assert "fetch(url" in line and "PATCH" in line and "http" not in line


def test_a_live_review_that_cites_the_patch_line_catches_it_and_the_scan_still_does_not(tmp_path):
    line = LlmFinding(kind="undeclared_data_flow", severity="blocker", claim="Manifest says read-only", actual="The tool PATCHes a SharePoint list", file="main.ts", line=7, quote='await fetch(url, { method: "PATCH"')
    reviewer = CachedReviewer(tmp_path, "m", OpenAIReviewer("m", None, FakeClient([line])), MockAiReviewer({}))
    live, _, _ = build_service(DATA, ":memory:", reviewer=reviewer)
    scan_only, _, _ = build_service(DATA, ":memory:", ai_review=False)
    caught = live.check(S9)
    assert caught.decision.tier.label == "Blocked" and caught.ai.verified == 1
    assert [f.evidence.layer for f in caught.decision.findings] == ["openai-review"]
    assert scan_only.check(S9).decision.tier.label == "Tier 1"
