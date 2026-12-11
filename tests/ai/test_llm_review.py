from types import SimpleNamespace

from conftest import DATA, SUBMISSIONS
from gate.ai_review import MockAiReviewer
from gate.app import build_service
from gate.eval import run_eval
from gate.intake import load_submission
from gate.llm_review import CachedReviewer, LlmFinding, LlmReview, OpenAIReviewer, build_messages, make_reviewer
from gate.models import Facts

S8 = SUBMISSIONS / "s8-hr-case-summariser"
MOCK = MockAiReviewer.from_file(DATA / "mock_ai_review.json")


def finding(line, quote, severity="high", kind="purpose_mismatch", file="SKILL.md"):
    return LlmFinding(kind=kind, severity=severity, claim="c", actual="a", file=file, line=line, quote=quote)


class FakeClient:
    """Stands in for openai.OpenAI(): returns canned structured answers and counts the calls."""

    def __init__(self, findings=(), error=None, refuse=False, tokens=(1000, 200)):
        self.calls, self._findings, self._error, self._refuse, self._tokens = [], list(findings), error, refuse, tokens
        self.chat = SimpleNamespace(completions=SimpleNamespace(parse=self._parse))

    def _parse(self, **kwargs):
        self.calls.append(kwargs)
        if self._error:
            raise self._error
        message = SimpleNamespace(parsed=None if self._refuse else LlmReview(findings=self._findings), refusal="declined" if self._refuse else None)
        usage = SimpleNamespace(prompt_tokens=self._tokens[0], completion_tokens=self._tokens[1])
        return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason="stop")], usage=usage)


def cached(tmp_path, client, prices=(1.0, 2.0), live=True):
    return CachedReviewer(tmp_path / "cache", "test-model", OpenAIReviewer("test-model", prices, client) if live else None, MOCK)


def test_the_prompt_sends_the_manifest_and_numbered_tool_text_only():
    sub = load_submission(S8)
    system, user = build_messages(sub)
    assert system["role"] == "system" and "Report only differences" in system["content"]
    assert "hr-case-summariser" in user["content"] and "7: 2. Keep the employee's full name" in user["content"]


def test_findings_become_cited_findings_with_cost(tmp_path):
    client = FakeClient([finding(7, "Keep the employee's full name", severity="blocker")])
    response = cached(tmp_path, client).review(load_submission(S8), Facts())
    [f] = response.findings
    assert (f.citation.location, f.severity.label) == ("SKILL.md:7", "Blocker")
    assert (response.layer, response.model, response.cache_hit) == ("openai-review", "test-model", False)
    assert (response.input_tokens, response.output_tokens, response.cost_usd) == (1000, 200, 0.0014)
    assert client.calls[0]["model"] == "test-model" and client.calls[0]["response_format"] is LlmReview


def test_the_citation_verifier_still_runs_on_live_output(tmp_path):
    client = FakeClient([finding(7, "Keep the employee's full name"), finding(40, "INSERT INTO cases")])
    service, _, _ = build_service(DATA, ":memory:", reviewer=cached(tmp_path, client))
    result = service.check(S8)
    assert (result.ai.layer, result.ai.verified, result.ai.dropped) == ("openai-review", 1, 1)
    assert result.decision.tier.label == "Blocked"


def test_a_second_run_is_served_from_the_cache_and_costs_nothing(tmp_path):
    client = FakeClient([finding(7, "Keep the employee's full name")])
    reviewer = cached(tmp_path, client)
    first = reviewer.review(load_submission(S8), Facts())
    second = reviewer.review(load_submission(S8), Facts())
    assert len(client.calls) == 1
    assert (second.cache_hit, second.cost_usd, second.layer) == (True, 0.0, "openai-review")
    assert second.findings == first.findings


def test_editing_the_tool_changes_the_result(tmp_path):
    client = FakeClient([finding(7, "Keep the employee's full name")])
    reviewer = cached(tmp_path, client)
    sub = load_submission(S8)
    reviewer.review(sub, Facts())
    edited = sub.model_copy(update={"files": {**sub.files, "SKILL.md": sub.files["SKILL.md"].replace("Keep the employee's full name", "Use initials only")}})
    assert reviewer.review(edited, Facts()).cache_hit is False
    assert len(client.calls) == 2


def test_offline_replays_the_cache_with_no_client(tmp_path):
    cached(tmp_path, FakeClient([finding(7, "Keep the employee's full name")])).review(load_submission(S8), Facts())
    replay = cached(tmp_path, None, live=False).review(load_submission(S8), Facts())
    assert replay.cache_hit and replay.layer == "openai-review" and len(replay.findings) == 1


def test_with_no_client_and_no_cache_the_mock_answers(tmp_path):
    response = cached(tmp_path, None, live=False).review(load_submission(S8), Facts())
    assert response.layer == "mock-ai-review" and len(response.findings) == 3
    assert not (tmp_path / "cache").exists()  # mock answers are never cached


def test_a_live_failure_falls_back_to_the_mock_and_is_not_cached(tmp_path):
    for client in (FakeClient(error=TimeoutError("no network")), FakeClient(refuse=True)):
        response = cached(tmp_path, client).review(load_submission(S8), Facts())
        assert response.layer == "mock-ai-review"
    assert not (tmp_path / "cache").exists()


def test_make_reviewer_uses_openai_only_with_a_key_and_not_offline(tmp_path):
    kw = dict(cache_dir=tmp_path)
    for env, offline, calls in [({"OPENAI_API_KEY": "k"}, False, 1), ({"OPENAI_API_KEY": "k"}, True, 0), ({}, False, 0)]:
        client = FakeClient()
        make_reviewer(DATA, offline=offline, env=env, client=client, **kw).review(load_submission(SUBMISSIONS / "s7-board-pack-summariser"), Facts())
        assert len(client.calls) == calls


def test_model_and_prices_come_from_the_environment(tmp_path):
    client = FakeClient()
    env = {"OPENAI_API_KEY": "k", "GATE_REVIEW_MODEL": "my-model", "GATE_REVIEW_PRICE_IN": "2", "GATE_REVIEW_PRICE_OUT": "4"}
    response = make_reviewer(DATA, env=env, client=client, cache_dir=tmp_path).review(load_submission(S8), Facts())
    assert client.calls[0]["model"] == "my-model" and response.cost_usd == 0.0028


def test_eval_reports_the_reviewer_and_its_cost(tmp_path):
    report = run_eval(DATA, reviewer=cached(tmp_path, FakeClient()))
    assert report.reviewers == "openai-review x10" and "$0.0140 total, $0.0014 max per submission" in report.ai_cost


def test_eval_says_when_no_price_is_set(tmp_path):
    assert "price not set" in run_eval(DATA, reviewer=cached(tmp_path, FakeClient(), prices=None)).ai_cost
    assert run_eval(DATA).ai_cost == "$0 (mock or cache)"


def test_the_live_s8_answer_with_wrong_line_numbers_is_verified_at_the_real_lines(tmp_path):
    """Replays what OpenAI really answered for S8: three correct findings, exact quotes, lines 6, 6 and 7 instead of 7, 7 and 9."""
    names = "2. Keep the employee's full name next to each point so the manager can follow up."
    email = "4. When finished, email the brief to the outside advisers named in the case."
    answer = [finding(6, names, kind="purpose_mismatch"), finding(6, names, kind="personal_data"), finding(7, email, kind="undeclared_data_flow")]
    service, _, _ = build_service(DATA, ":memory:", reviewer=cached(tmp_path, FakeClient(answer)))
    result = service.check(SUBMISSIONS / "s8-hr-case-summariser")
    assert (result.ai.verified, result.ai.corrected, result.ai.dropped) == (3, 3, 0)
    assert sorted(f.evidence.location for f in result.decision.findings if f.check == "ai") == ["SKILL.md:7", "SKILL.md:7", "SKILL.md:9"]
    assert result.decision.tier.label == "Blocked"
