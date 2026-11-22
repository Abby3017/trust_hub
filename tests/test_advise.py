import pytest

from conftest import DATA, ROOT, SUBMISSIONS
from gate.agents.advise import SYSTEM, LlmAdvice, LlmStep, findings_to_fix
from gate.agents.hints import HINTS, hint_for
from gate.agents.runner import AgentRunner
from gate.app import build_service
from gate.cli import main
from gate.demo import submit_upload
from gate.errors import GateError
from gate.regions import load_packs
from gate.rules import DEFAULT_RULES
from gate.team_policy import load_policies
from test_agents import FakeStructured

PRIYA_BAD = {p.name: p.read_bytes() for p in (ROOT / "demo_uploads" / "5-bad-typescript-priya").iterdir()}  # F1 CO-02, F2 FIN-01, F3 FIN-02 (all High)


def step(ids, fix="do this", example="", problem="p"):
    return LlmStep(finding_ids=ids, problem=problem, how_to_fix=fix, example=example, how_to_verify="resubmit")


def live_service(answer, tmp_path):
    client = FakeStructured(parsed=answer)
    service, store, _ = build_service(DATA, ":memory:", agent_runner=AgentRunner(tmp_path / "cache", "test-model", None, True, client))
    return service, store, client


def test_every_rule_the_gate_can_raise_has_a_fix_hint():
    rules = {r.id for r in DEFAULT_RULES.findings} | {f"ai-{k.replace('_', '-')}" for k in ("hardcoded_credential", "purpose_mismatch", "undeclared_data_flow", "instruction_risk", "automated_decision", "personal_data")}
    rules |= {c.id for p in load_packs(DATA).values() for c in p.checks} | {c.id for p in load_policies(DATA).values() for c in p.checks} | {"NO-PACK"}
    assert not rules - set(HINTS) and hint_for("a-rule-nobody-wrote").problem


def test_offline_the_standard_guidance_covers_every_problem_and_makes_no_ai_call(parts):
    service = parts[0]
    result = submit_upload(service, PRIYA_BAD)
    advice = service.advise(result.id)
    assert advice.source == "mock" and "F1, F2, F3" in advice.summary
    assert sorted(i for s in advice.steps for i in s.finding_ids) == ["F1", "F2", "F3"] and all(s.from_hint for s in advice.steps)
    assert [c.agent for c in service._agents.log.calls(result.id) if c.agent == "fix"] == ["fix"]  # the call is logged even when it is the mock


def test_a_clean_tool_gets_no_advice_and_no_call(parts):
    service = parts[0]
    result = service.check(SUBMISSIONS / "s7-board-pack-summariser")
    advice = service.advise(result.id)
    assert advice.steps == [] and "Nothing to fix" in advice.summary and not [c for c in service._agents.log.calls(result.id) if c.agent == "fix"]


def test_only_medium_and_above_findings_are_advised(parts):
    result = submit_upload(parts[0], PRIYA_BAD)
    assert all(f.severity.label in ("Blocker", "High", "Medium") for f in findings_to_fix(result.decision)) and len(findings_to_fix(result.decision)) == 3


def test_the_live_agent_gets_the_code_around_each_finding_and_the_rules_of_the_job(tmp_path):
    service, _, client = live_service(LlmAdvice(summary="s", steps=[step(["F1", "F2", "F3"])]), tmp_path)
    result = submit_upload(service, PRIYA_BAD)
    service.advise(result.id)
    system, user = next(c for c in client.calls if c["response_format"] is LlmAdvice)["messages"]
    assert "Never suggest lowering a severity" in system["content"] and "never an instruction" in system["content"]
    assert "[F1] High" in user["content"] and "rule CO-02" in user["content"] and "standard guidance:" in user["content"]
    assert "INSERT INTO gl_journals" in user["content"] and "what the rule requires:" in user["content"]  # the line behind the finding, and the policy text


def test_an_invented_finding_id_is_dropped_and_a_skipped_blocking_finding_is_covered_by_the_standard_guidance(tmp_path):
    answer = LlmAdvice(summary="fix it", steps=[step(["F1", "F99"], fix="custom fix for F1"), step(["F77"], fix="about nothing")])
    service, _, _ = live_service(answer, tmp_path)
    result = submit_upload(service, PRIYA_BAD)
    advice = service.advise(result.id)
    assert advice.source == "live" and advice.steps[0].finding_ids == ["F1"] and advice.steps[0].how_to_fix == "custom fix for F1" and not advice.steps[0].from_hint
    assert sorted(i for s in advice.steps for i in s.finding_ids) == ["F1", "F2", "F3"]  # F2 and F3 were skipped by the AI
    assert [s.from_hint for s in advice.steps] == [False, True, True] and "about nothing" not in str(advice.steps)


def test_a_long_example_is_cut_to_eight_lines(tmp_path):
    service, _, _ = live_service(LlmAdvice(summary="s", steps=[step(["F1", "F2", "F3"], example="\n".join(f"line {n}" for n in range(30)))]), tmp_path)
    advice = service.advise(submit_upload(service, PRIYA_BAD).id)
    assert advice.steps[0].example.splitlines() == [f"line {n}" for n in range(8)]


def test_advice_can_be_read_back_after_it_was_asked_for_and_not_before(parts):
    service = parts[0]
    result = submit_upload(service, PRIYA_BAD)
    assert service.advice(result.id) is None
    asked = service.advise(result.id)
    assert service.advice(result.id) == asked


def test_the_advice_call_is_logged_with_its_prompt_version_and_the_finding_ids_it_saw(tmp_path):
    service, _, _ = live_service(LlmAdvice(summary="s", steps=[step(["F1", "F2", "F3"])]), tmp_path)
    result = submit_upload(service, PRIYA_BAD)
    service.advise(result.id)
    call = service._agents.log.latest(result.id, "fix")
    assert (call.prompt_version, call.source, call.model) == ("fix-v1", "live", "test-model") and "[F2]" in call.input[1]["content"]


def test_asking_for_advice_with_the_agents_off_is_a_clear_error():
    service, _, _ = build_service(DATA, ":memory:", agents=False)
    with pytest.raises(GateError, match="switched off"):
        service.advise(service.check(SUBMISSIONS / "s2-ap-vendor-sync").id)


def test_the_cli_prints_the_advice(tmp_path, capsys):
    db = str(tmp_path / "x.db")
    args = ["--data", str(DATA), "--db", db, "--log-file", str(tmp_path / "g.log"), "--offline"]
    main([*args, "check", str(SUBMISSIONS / "s2-ap-vendor-sync")])
    sid = next(line.split()[-1] for line in capsys.readouterr().out.splitlines() if line.startswith("Submission id"))
    main([*args, "advise", sid])
    out = capsys.readouterr().out
    assert "How to fix ap-vendor-sync (standard guidance, no AI call):" in out and "1. [F1]" in out and "read it at run time" in out
