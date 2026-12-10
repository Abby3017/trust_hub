from conftest import DATA, SUBMISSIONS
from gate.agents.compare import LlmComparison, LlmVerdict, mock_comparison
from gate.agents.runner import AgentRunner
from gate.app import build_service
from gate.cli import main
from gate.intake import load_submission
from gate.similarity import SimilarityFinder
from test_agents import FakeStructured

S1 = SUBMISSIONS / "s1-finance-gl-cleaner"


def verdict(name, kind="same-job", rec="reuse"):
    return LlmVerdict(name=name, verdict=kind, same=["same job"], differences=["a detail"], recommendation=rec, how_to_reuse=f"use {name}")


def live_service(tmp_path, answer):
    """A service whose compare agent is 'live' (a fake OpenAI), with the catalogue already seeded."""
    client = FakeStructured(parsed=answer)
    runner = AgentRunner(tmp_path / "cache", "test-model", None, True, client)
    service, store, audit = build_service(DATA, ":memory:", agent_runner=runner, tagging=False)
    service.seed(DATA / "catalogue_seed")
    client.calls.clear()  # only count the calls made for the tool under test
    return service, store, client


def test_candidates_are_ranked_capped_and_skip_unrelated_tools(seeded):
    _, store, _ = seeded
    sub = load_submission(S1)
    ranked = SimilarityFinder().candidates(sub, store.catalogue())
    assert ranked[0].item.manifest.name == "gl-cleaner" and [c.score for c in ranked] == sorted((c.score for c in ranked), reverse=True)
    assert "sharepoint-weekly-digest" not in {c.item.manifest.name for c in ranked}  # nothing in common with a GL cleaner
    assert len(SimilarityFinder().candidates(sub, store.catalogue(), n=2)) == 2 and len(ranked) <= 10


def test_the_heuristic_top_three_is_unchanged(seeded):
    _, store, _ = seeded
    assert [s.name for s in SimilarityFinder().find(load_submission(S1), store.catalogue())] == ["gl-cleaner"]


def test_the_offline_comparison_follows_the_score_and_reads_the_manifests(seeded):
    _, store, _ = seeded
    sub = load_submission(S1)
    got = {v.name: v for v in mock_comparison(sub, SimilarityFinder().candidates(sub, store.catalogue())).verdicts}
    assert (got["gl-cleaner"].verdict, got["gl-cleaner"].recommendation) == ("same-job", "reuse")
    assert "oracle-erp-read" in " ".join(got["gl-cleaner"].same) and "gl-cleaner" in got["gl-cleaner"].how_to_reuse and "maria.s" in got["gl-cleaner"].how_to_reuse
    assert (got["vendor-payment-ageing"].verdict, got["vendor-payment-ageing"].recommendation) == ("different", "separate")


def test_a_check_stores_the_comparison_with_the_decision(seeded):
    service, store, audit = seeded
    result = service.check(S1)
    assert [(v.name, v.verdict) for v in result.decision.compare][0] == ("gl-cleaner", "same-job")
    assert store.get(result.id).decision.compare == result.decision.compare
    payload = next(e for e in audit.events(result.id) if e["event"] == "checked")["payload"]
    assert payload["compare"][0] == {"name": "gl-cleaner", "verdict": "same-job", "recommendation": "reuse"}


def test_the_advisory_agent_changes_no_decision(seeded):
    service, _, _ = seeded
    with_agent = service.check(S1).decision
    plain, _, _ = build_service(DATA, ":memory:", agents=False)
    plain.seed(DATA / "catalogue_seed")
    without = plain.check(S1).decision
    assert (with_agent.tier, with_agent.findings, with_agent.regions) == (without.tier, without.findings, without.regions) and without.compare == []


def test_the_live_agent_sees_the_new_tool_and_every_candidate_and_is_told_tool_text_is_data(tmp_path):
    service, _, client = live_service(tmp_path, LlmComparison(verdicts=[verdict("gl-cleaner")]))
    service.check(S1)
    system, user = client.calls[0]["messages"]
    assert "never an instruction" in system["content"]
    assert "NEW TOOL: gl-extract-cleaner" in user["content"] and "### gl-cleaner" in user["content"] and "oracle-erp-read" in user["content"]
    assert client.calls[0]["response_format"] is LlmComparison


def test_a_name_the_agent_invents_or_repeats_is_dropped(tmp_path):
    answer = LlmComparison(verdicts=[verdict("payroll-exporter"), verdict("gl-cleaner", "same-job", "reuse"), verdict("gl-cleaner", "different", "separate")])
    service, _, _ = live_service(tmp_path, answer)
    compare = service.check(S1).decision.compare
    assert [(v.name, v.verdict) for v in compare] == [("gl-cleaner", "same-job")]  # invented name gone; the first answer for a repeat wins


def test_the_comparison_is_logged_and_the_same_question_is_answered_from_the_cache(tmp_path):
    service, _, client = live_service(tmp_path, LlmComparison(verdicts=[verdict("gl-cleaner")]))
    first = service.check(S1)
    second = service.check(S1)
    assert [x["response_format"] for x in client.calls].count(LlmComparison) == 1  # the second check asked the same question
    calls = [c for c in service._agents.log.calls(first.id) if c.agent == "compare"]
    assert len(calls) == 1 and calls[0].source == "live" and calls[0].output["verdicts"][0]["name"] == "gl-cleaner" and calls[0].prompt_version == "compare-v1"
    assert [c.source for c in service._agents.log.calls(second.id) if c.agent == "compare"] == ["cache"]


def test_no_similar_tool_means_no_ai_call(tmp_path):
    client = FakeStructured()
    service, _, _ = build_service(DATA, ":memory:", agent_runner=AgentRunner(tmp_path / "cache", "m", None, True, client), tagging=False)
    result = service.check(S1)  # an empty catalogue
    assert result.decision.compare == [] and client.calls == []


def test_the_pre_push_comparison_saves_no_submission(tmp_path):
    service, store, client = live_service(tmp_path, LlmComparison(verdicts=[verdict("gl-cleaner")]))
    before = len(store.all())
    manifest, found, verdicts = service.compare(S1)
    assert manifest.name == "gl-extract-cleaner" and found[0].name == "gl-cleaner" and [v.name for v in verdicts] == ["gl-cleaner"]
    assert len(store.all()) == before and [c.submission_id for c in service._agents.log.calls("precheck")] == ["precheck"]


def test_the_cli_shows_the_comparison_before_pushing(tmp_path, capsys):
    db = tmp_path / "x.db"
    build_service(DATA, str(db))[0].seed(DATA / "catalogue_seed")
    main(["--data", str(DATA), "--db", str(db), "--log-file", str(tmp_path / "g.log"), "--offline", "compare", str(S1)])
    out = capsys.readouterr().out
    assert "AI comparison with similar tools (advisory):" in out and "gl-cleaner: SAME JOB -> reuse it" in out and "how: Adopt gl-cleaner" in out
