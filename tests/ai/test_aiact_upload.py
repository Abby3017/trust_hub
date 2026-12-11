"""The EU AI Act check inside the upload analysis: when it runs, what it does to the result, and the sign-off. Replays committed live answers."""
from pathlib import Path

import pytest

from gate.aiact.assess import Assessor
from gate.aiact.eval import load_cases
from gate.aiact.models import UseCase, Verdict
from gate.aiact.upload import applies, assess_tool, findings
from gate.app import build_service
from gate.demo import preview_upload, with_ai_system
from gate.agents.runner import make_runner
from gate.errors import ReviewError
from gate.intake import load_submission
from gate.models import AiSystem, BehaviourTag, Citation, Decision

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"
CV = ROOT / "demo_uploads" / "7-eu-cv-shortlist-omar"


@pytest.fixture()
def assessor() -> Assessor:
    return Assessor(DATA, make_runner(DATA, offline=True))


def manifest(folder: Path = CV, **changes):
    return load_submission(folder).manifest.model_copy(update=changes)


def tag(name: str) -> BehaviourTag:
    return BehaviourTag(tag=name, citation=Citation(location="main.py:1", quote="x"))


def test_the_check_says_why_it_does_not_apply(assessor):
    assert applies(manifest(regions=["uk"]), assessor) == (False, "the tool is not meant for the EU")
    no_ai = manifest(type="workflow", llm=manifest().llm.model_copy(update={"used": False}), ai_system=None)
    assert "no AI is declared" in applies(no_ai, assessor)[1]
    plain = manifest(purpose="Formats the weekly cost report.", personal_data=False, ai_system=None, privacy=manifest().privacy.model_copy(update={"categories": []}))
    assert applies(plain, assessor)[0] is False
    assert applies(plain, assessor, [tag("decides.about_person")]) == (True, "decides about a person")  # a tag can switch the check on
    assert applies(manifest(personal_data=False, privacy=plain.privacy), assessor)[0] is True  # so can the words alone


def test_a_high_risk_tool_puts_the_eu_in_review_and_needs_a_written_reason(tmp_path):
    committed = make_runner(DATA, offline=True, env={}, cache_dir=ROOT / "cache")  # tests otherwise point at an empty cache
    service, store, audit = build_service(DATA, str(tmp_path / "gate.db"), agent_runner=committed)
    result = service.check(CV)
    d = result.decision
    assert d.ai_act.source == "cache" and d.ai_act.verdict.result == "high_risk"
    assert [(c.status, c.name) for c in d.checks()][-1] == ("Needs sign-off", "EU AI Act")
    assert d.region_status("eu") == "review"
    assert [f.rule for f in d.findings if f.check == "aiact"] == ["AIA-HIGH"]
    with pytest.raises(ReviewError, match="needs a reason"):
        service.review(result.id, "approved", "maria.s")
    with pytest.raises(ReviewError, match="not in the org roster"):
        service.review(result.id, "approved", "nobody-at-all", "x")
    service.review(result.id, "approved", "maria.s", "Confirmed high-risk: oversight plan agreed with HR")
    assert store.get(result.id).decision.ai_act.sign_off.person == "maria.s"
    assert "ai_act_signed_off" in [e["event"] for e in audit.events(result.id)]


def test_with_nothing_cached_offline_the_result_never_rests_on_canned_facts(assessor):
    record = assess_tool(manifest(name="brand-new-tool"), assessor, [], "t")
    assert record.source == "mock" and record.verdict.result == "needs_human"
    assert record.facts == [] and "no AI answer" in record.verdict.human_reasons[0]


def test_a_prohibited_result_blocks_the_eu(assessor):
    case = next(c for c in load_cases(DATA) if c["id"] == "emotion-at-work")
    record = assessor.assess(UseCase(id=case["id"], **case["use_case"]))
    d = Decision(regions=["eu"], findings=findings(record), ai_act=record)
    assert d.region_status("eu") == "blocked" and d.block_reason


def test_a_code_tag_forces_a_person_and_could_not_tell_is_never_approvable(assessor):
    m = manifest(ai_system=None)
    cleared = assessor.assess(UseCase(id="spam-filter", description="x")).model_copy(update={"source": "cache", "verdict": Verdict(result="not_high_risk", basis=[])})
    stub = type("Stub", (), {"assess": lambda self, uc, sid=None: cleared})()
    record = assess_tool(m, stub, [tag("decides.about_person")], "t")
    assert record.verdict.result == "needs_human"
    assert Decision(regions=["eu"], ai_act=record).region_status("eu") == "review"


def test_the_form_answers_are_written_into_tool_yaml():
    files = {p.name: p.read_bytes() for p in CV.iterdir()}
    changed = with_ai_system(files, AiSystem(affected_people="Interns"), preview_upload(files).ai_system)
    assert preview_upload(changed).ai_system.affected_people == "Interns"
