import json
import logging
from contextlib import nullcontext

import pytest

from conftest import DATA, SUBMISSIONS
from gate import observability, tracing
from gate.app import build_service
from gate.llm_review import CachedReviewer, LlmFinding, OpenAIReviewer
from gate.ai_review import MockAiReviewer
from gate.models import Severity
from test_llm_review import FakeClient as FakeOpenAI


class FakeObservation:
    def __init__(self, kwargs):
        self.kwargs, self.updates, self.exit_args = kwargs, [], None

    def update(self, **fields):
        self.updates.append(fields)


class FakeContext:
    def __init__(self, observation):
        self.observation = observation

    def __enter__(self):
        return self.observation

    def __exit__(self, *args):
        self.observation.exit_args = args


class FakeLangfuse:
    """Records what the gate sends, standing in for the Langfuse client."""

    def __init__(self):
        self.observations, self.scores, self.attributes, self.down = [], [], [], False

    def start_as_current_observation(self, **kwargs):
        if self.down:
            raise RuntimeError("langfuse is down")
        obs = FakeObservation(kwargs)
        self.observations.append(obs)
        return FakeContext(obs)

    def propagate_attributes(self, **kwargs):
        self.attributes.append(kwargs)
        return nullcontext()

    def get_current_trace_id(self):
        return "trace-123"

    def create_score(self, **kwargs):
        self.scores.append(kwargs)

    def flush(self):
        pass

    def names(self):
        return [o.kwargs["name"] for o in self.observations]


@pytest.fixture
def langfuse(monkeypatch):
    fake = FakeLangfuse()
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-test")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-test")
    monkeypatch.delenv("GATE_TRACING", raising=False)
    tracing.set_client(fake)
    yield fake
    tracing.set_client(None)


def checked_payload(audit, sid):
    return next(e for e in audit.events(sid) if e["event"] == "checked")["payload"]


def test_tracing_is_off_without_keys_and_the_audit_payload_is_unchanged(parts, monkeypatch):
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    service, store, audit = parts
    result = service.check(SUBMISSIONS / "s7-board-pack-summariser")
    assert not tracing.enabled() and "trace_id" not in checked_payload(audit, result.id)
    assert store.get(result.id).decision.trace_id is None


def test_the_switch_can_turn_tracing_off_even_with_keys(langfuse, monkeypatch):
    monkeypatch.setenv("GATE_TRACING", "off")
    assert not tracing.enabled()


def test_one_trace_per_submission_with_a_step_for_each_layer(langfuse, parts):
    service, _, _ = parts
    result = service.check(SUBMISSIONS / "s4-timesheet-anomaly")
    assert langfuse.names() == ["gate.check", "analyzer:mock-gitleaks", "analyzer:mock-semgrep", "ai-review", "country-law", "company-and-team-policy", "duplicate-check"]
    assert langfuse.attributes == [{"trace_name": "gate.check", "session_id": result.id, "tags": ["analytics", "code"], "metadata": {"tool": "timesheet-anomaly", "version": "1.0"}}]


def test_the_trace_id_links_the_audit_rows_and_the_stored_decision(langfuse, parts):
    service, store, audit = parts
    result = service.check(SUBMISSIONS / "s4-timesheet-anomaly")
    assert checked_payload(audit, result.id)["trace_id"] == "trace-123"
    assert next(e for e in audit.events(result.id) if e["event"] == "submitted")["payload"]["trace_id"] == "trace-123"
    assert store.get(result.id).decision.trace_id == "trace-123"


def test_the_root_records_the_decision_and_the_four_checks(langfuse, parts):
    service, _, _ = parts
    service.check(SUBMISSIONS / "s4-timesheet-anomaly")
    output = langfuse.observations[0].updates[-1]["output"]
    assert output["decision"] == "Tier 2 (approvable in: US · review: UK · blocked in: EU)"
    assert output["checks"]["Country law"] == "Failed" and any("EU-04" in f for f in output["findings"])


def test_the_ai_step_records_what_was_verified_and_what_was_dropped(langfuse, parts):
    service, _, _ = parts
    service.check(SUBMISSIONS / "s8-hr-case-summariser")
    step = next(o for o in langfuse.observations if o.kwargs["name"] == "ai-review")
    output = step.updates[-1]["output"]
    assert output["verified"] == ["SKILL.md:7", "SKILL.md:9"] and output["dropped (citation did not check out)"] == ["SKILL.md:40"]


def test_a_reviewer_s_actions_become_scores_on_the_same_trace(langfuse, parts):
    service, _, _ = parts
    result = service.check(SUBMISSIONS / "s5-cost-report-emailer")
    service.set_severity(result.id, "F1", Severity.LOW, "team.manager", "public report")
    service.review(result.id, "approved", "team.manager", "fine")
    assert [(s["trace_id"], s["name"]) for s in langfuse.scores] == [("trace-123", "severity_changed"), ("trace-123", "reviewer_outcome")]
    assert "egress-allowlist: High -> Low by team.manager" in langfuse.scores[0]["value"] and langfuse.scores[0]["comment"] == "public report"
    assert langfuse.scores[1]["value"] == "approved"


def test_a_langfuse_outage_never_blocks_a_check(langfuse, parts):
    langfuse.down = True
    service, store, audit = parts
    result = service.check(SUBMISSIONS / "s2-ap-vendor-sync")
    assert result.decision.tier.label == "Blocked" and "trace_id" not in checked_payload(audit, result.id)
    service.review(result.id, "rejected", "team.manager")  # scoring with no trace id is skipped too


def test_an_error_inside_a_step_is_not_hidden_by_tracing(langfuse):
    with pytest.raises(ValueError, match="boom"):
        with tracing.span("step"):
            raise ValueError("boom")
    assert langfuse.observations[0].exit_args[0] is ValueError  # Langfuse is told the step failed


def reviewer(tmp_path, client):
    return CachedReviewer(tmp_path / "cache", "test-model", OpenAIReviewer("test-model", (1.0, 2.0), client), MockAiReviewer({}))


def test_the_ai_call_is_a_generation_with_model_prompt_version_usage_and_cost(langfuse, tmp_path):
    finding = LlmFinding(kind="purpose_mismatch", severity="high", claim="c", actual="a", file="SKILL.md", line=7, quote="Keep the employee's full name")
    service, _, _ = build_service(DATA, ":memory:", reviewer=reviewer(tmp_path, FakeOpenAI([finding])))
    service.check(SUBMISSIONS / "s8-hr-case-summariser")
    [call] = [o for o in langfuse.observations if o.kwargs["name"] == "llm:review"]
    assert call.kwargs["as_type"] == "generation" and call.kwargs["model"] == "test-model"
    assert call.kwargs["metadata"] == {"prompt_version": "review-v1"} and call.kwargs["input"][0]["role"] == "system"
    assert call.updates[-1]["usage_details"] == {"input": 1000, "output": 200} and call.updates[-1]["cost_details"] == {"total": 0.0014}


def test_a_cache_hit_and_a_fallback_are_visible_in_the_trace(langfuse, tmp_path):
    client = FakeOpenAI([])
    service, _, _ = build_service(DATA, ":memory:", reviewer=reviewer(tmp_path, client))
    service.check(SUBMISSIONS / "s7-board-pack-summariser")
    service.check(SUBMISSIONS / "s7-board-pack-summariser")
    assert "ai-review:cache-hit" in langfuse.names() and len(client.calls) == 1
    hit = next(o for o in langfuse.observations if o.kwargs["name"] == "ai-review:cache-hit")
    assert hit.kwargs["metadata"]["prompt_version"] == "review-v1" and len(hit.kwargs["metadata"]["cache_key"]) == 64

    service, _, _ = build_service(DATA, ":memory:", reviewer=reviewer(tmp_path / "other", FakeOpenAI(error=TimeoutError("no network"))))
    service.check(SUBMISSIONS / "s7-board-pack-summariser")
    fallback = next(o for o in langfuse.observations if o.kwargs["name"] == "ai-review:fallback-to-mock")
    assert fallback.kwargs["level"] == "WARNING" and "no network" in fallback.kwargs["status_message"]


@pytest.fixture
def log_lines(tmp_path):
    path = tmp_path / "gate.log"
    observability.configure(path)
    yield lambda: [json.loads(line) for line in path.read_text().splitlines()]
    logging.getLogger("gate").handlers = []


def test_every_log_line_for_a_check_carries_the_submission_id(parts, log_lines):
    service, _, _ = parts
    result = service.check(SUBMISSIONS / "s8-hr-case-summariser")
    lines = log_lines()
    assert {"layer_done", "ai_review_done", "submitted", "checked"} <= {line["event"] for line in lines}
    assert all(line["submission_id"] == result.id for line in lines)


def test_the_id_is_not_left_on_log_lines_after_the_check(parts, log_lines):
    service, _, _ = parts
    service.check(SUBMISSIONS / "s7-board-pack-summariser")
    service.similar(SUBMISSIONS / "s1-finance-gl-cleaner")  # a pre-push check is not a submission
    assert "submission_id" not in log_lines()[-1] and log_lines()[-1]["event"] == "similar_checked"
