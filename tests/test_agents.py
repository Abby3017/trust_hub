import sqlite3
from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from gate import tracing
from gate.agents.log import AgentLog
from gate.agents.models import AgentCall, AuditVerdict, GuardResult
from gate.agents.runner import AgentRunner, AgentSpec, make_runner
from gate.db import connect
from test_tracing import langfuse  # noqa: F401  (the fixture: a fake Langfuse client with keys set)

SPEC = AgentSpec(name="compare", prompt_name="tool-gate-compare", version="v1", system="You compare tools.")


class Reply(BaseModel):
    text: str


class FakeStructured:
    """Stands in for openai.OpenAI(): returns a canned structured answer and counts the calls."""

    def __init__(self, text="live answer", error=None, refuse=False, parsed=None):
        self.calls, self._text, self._error, self._refuse, self._parsed = [], text, error, refuse, parsed
        self.chat = SimpleNamespace(completions=SimpleNamespace(parse=self._parse))

    def _parse(self, **kwargs):
        self.calls.append(kwargs)
        if self._error:
            raise self._error
        schema = kwargs.get("response_format")
        if self._parsed is not None and isinstance(self._parsed, schema):
            answer = self._parsed
        elif schema.__name__ == "LlmAudit":  # the auditor's call: by default it finds nothing wrong
            answer = schema(calls=[], summary="all in scope")
        else:
            answer = self._parsed or Reply(text=self._text)
        message = SimpleNamespace(parsed=None if self._refuse else answer, refusal="declined" if self._refuse else None)
        return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason="stop")], usage=SimpleNamespace(prompt_tokens=1000, completion_tokens=200))


def mock():
    return Reply(text="mock answer")


def runner(tmp_path, client=None, live=True, log=None):
    return AgentRunner(tmp_path / "cache", "test-model", (1.0, 2.0), live, client, log)


def test_a_live_call_returns_the_structured_answer_with_usage_and_cost(tmp_path):
    client = FakeStructured()
    out = runner(tmp_path, client).run(SPEC, "compare these", Reply, mock, "sub1")
    assert (out.parsed.text, out.source, out.model) == ("live answer", "live", "test-model")
    assert (out.input_tokens, out.output_tokens, out.cost_usd) == (1000, 200, 0.0014)
    sent = client.calls[0]
    assert sent["model"] == "test-model" and sent["response_format"] is Reply
    assert [m["role"] for m in sent["messages"]] == ["system", "user"] and sent["messages"][1]["content"] == "compare these"


def test_the_same_question_is_answered_from_the_cache_for_free(tmp_path):
    client = FakeStructured()
    r = runner(tmp_path, client)
    r.run(SPEC, "q", Reply, mock, "s")
    second = r.run(SPEC, "q", Reply, mock, "s")
    assert len(client.calls) == 1 and (second.source, second.cost_usd, second.parsed.text) == ("cache", 0.0, "live answer")
    r.run(SPEC, "a different question", Reply, mock, "s")
    assert len(client.calls) == 2  # a changed input is a new question


def test_the_prompt_version_and_the_model_are_part_of_the_cache_key(tmp_path):
    client = FakeStructured()
    r = runner(tmp_path, client)
    r.run(SPEC, "q", Reply, mock, "s")
    r.run(AgentSpec("compare", "tool-gate-compare", "v2", SPEC.system), "q", Reply, mock, "s")
    r.run(SPEC, "q", Reply, mock, "s", model="other-model")
    assert len(client.calls) == 3


def test_without_a_key_or_offline_the_mock_answers_and_nothing_is_cached(tmp_path):
    client = FakeStructured()
    out = runner(tmp_path, client, live=False).run(SPEC, "q", Reply, mock, "s")
    assert (out.source, out.model, out.parsed.text) == ("mock", "mock", "mock answer") and client.calls == []
    assert not (tmp_path / "cache").exists()


@pytest.mark.parametrize("client", [FakeStructured(error=TimeoutError("no network")), FakeStructured(refuse=True)])
def test_a_live_failure_or_refusal_falls_back_to_the_mock_and_is_not_cached(tmp_path, client):
    out = runner(tmp_path, client).run(SPEC, "q", Reply, mock, "s")
    assert out.source == "mock" and not (tmp_path / "cache").exists()


def test_offline_still_replays_a_cached_live_answer(tmp_path):
    runner(tmp_path, FakeStructured()).run(SPEC, "q", Reply, mock, "s")
    out = runner(tmp_path, None, live=False).run(SPEC, "q", Reply, mock, "s")
    assert (out.source, out.parsed.text) == ("cache", "live answer")


def test_make_runner_is_live_only_with_a_key_and_not_offline(tmp_path):
    from pathlib import Path

    data = Path("data")
    assert make_runner(data, env={"OPENAI_API_KEY": "k"}, cache_dir=tmp_path).live
    assert not make_runner(data, env={"OPENAI_API_KEY": "k"}, offline=True, cache_dir=tmp_path).live
    assert not make_runner(data, env={}, cache_dir=tmp_path).live
    assert make_runner(data, env={"GATE_REVIEW_MODEL": "m9"}, cache_dir=tmp_path).model == "m9"


@pytest.fixture
def log():
    return AgentLog(connect(":memory:"))


def test_every_call_is_logged_with_exactly_what_it_was_given_and_returned(tmp_path, log):
    out = runner(tmp_path, FakeStructured(), log=log).run(SPEC, "q", Reply, mock, "sub1")
    [call] = log.calls("sub1")
    assert call.id == out.call.id and (call.agent, call.source, call.model, call.prompt_version) == ("compare", "live", "test-model", "v1")
    assert call.input[1]["content"] == "q" and call.output == {"text": "live answer"} and (call.input_tokens, call.cost_usd) == (1000, 0.0014)


def test_the_log_keeps_order_returns_the_latest_and_stores_an_audit_verdict(log):
    for n in (1, 2):
        log.record(AgentCall(submission_id="s", agent="fix", source="mock", output={"n": n}))
    log.record(AgentCall(submission_id="other", agent="fix", source="mock"))
    assert [c.output["n"] for c in log.calls("s")] == [1, 2] and log.latest("s", "fix").output == {"n": 2} and log.latest("s", "compare") is None
    verdict = AuditVerdict(status="warning", guards=[GuardResult(name="g", ok=False, detail="d")], issues=["i"], judge="mock-judge")
    log.set_audit(log.latest("s", "fix").id, verdict)
    assert log.latest("s", "fix").audit == verdict and log.calls("s")[0].audit is None


def test_the_call_is_a_langfuse_step_with_a_generation_inside_it(tmp_path, langfuse, log):  # noqa: F811
    tracing.sync_prompt("tool-gate-compare", SPEC.system, "v1")
    out = runner(tmp_path, FakeStructured(), log=log).run(SPEC, "q", Reply, mock, "sub1")
    assert langfuse.names() == ["agent:compare", "llm:compare"]
    call = langfuse.observations[1]
    assert call.kwargs["as_type"] == "generation" and call.kwargs["model"] == "test-model" and call.kwargs["metadata"] == {"prompt_version": "v1"}
    assert call.kwargs["prompt"] is langfuse.prompts[("tool-gate-compare", "v1")]
    assert call.updates[-1]["usage_details"] == {"input": 1000, "output": 200} and call.updates[-1]["cost_details"] == {"total": 0.0014}
    assert out.observation_id == "obs-2" and log.calls("sub1")[0].observation_id == "obs-2" and log.calls("sub1")[0].trace_id == "trace-123"  # the generation, so a score lands on the AI call itself


def test_a_cache_hit_and_a_fallback_are_visible_in_the_trace(tmp_path, langfuse):  # noqa: F811
    r = runner(tmp_path, FakeStructured())
    r.run(SPEC, "q", Reply, mock, "s")
    r.run(SPEC, "q", Reply, mock, "s")
    assert langfuse.names() == ["agent:compare", "llm:compare", "agent:compare"]
    runner(tmp_path / "x", FakeStructured(error=TimeoutError("down"))).run(SPEC, "q", Reply, mock, "s")
    warn = [o for o in langfuse.observations if o.kwargs["name"] == "agent:compare"][-1]
    assert warn.updates[0]["level"] == "WARNING" and "down" in warn.updates[0]["status_message"]


def test_a_score_can_target_one_step_and_a_trace_has_a_link(langfuse):  # noqa: F811
    tracing.score("trace-123", "scope_ok", True, data_type="BOOLEAN", comment="fine", observation_id="obs-7")
    tracing.score("trace-123", "agents_in_scope", "yes")
    assert langfuse.scores[0]["observation_id"] == "obs-7" and "observation_id" not in langfuse.scores[1]
    assert tracing.trace_url("trace-123") == "http://langfuse.test/trace/trace-123" and tracing.trace_url(None) is None


def test_with_tracing_off_the_hooks_do_nothing(monkeypatch):
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    assert tracing.trace_url("t") is None
    tracing.score("t", "x", 1, observation_id="o")  # no error
