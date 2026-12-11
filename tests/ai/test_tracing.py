import json
import logging
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from conftest import DATA, SUBMISSIONS
from gate import observability, tracing
from gate.app import build_service
from gate.eval import run_eval
from gate.llm_review import PROMPT_NAME, PROMPT_VERSION, SYSTEM_PROMPT, CachedReviewer, LlmFinding, OpenAIReviewer, review_label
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
        self.prompts, self.datasets, self.experiments, self.experiment_error = {}, {}, [], None

    def get_prompt(self, name, label=None):
        if (name, label) not in self.prompts:
            raise LookupError("no such prompt")
        return self.prompts[(name, label)]

    def create_prompt(self, **kwargs):
        version = 1 + sum(1 for key in self.prompts if key[0] == kwargs["name"])
        self.prompts[(kwargs["name"], kwargs["labels"][0])] = SimpleNamespace(prompt=kwargs["prompt"], version=version)
        return self.prompts[(kwargs["name"], kwargs["labels"][0])]

    def create_dataset(self, **kwargs):
        self.datasets.setdefault(kwargs["name"], [])

    def create_dataset_item(self, **kwargs):
        self.datasets[kwargs["dataset_name"]].append(kwargs)

    def get_dataset(self, name):
        return FakeDataset(self, name)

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

    def get_current_observation_id(self):
        return f"obs-{len(self.observations)}"  # the newest step is the current one

    def get_trace_url(self, trace_id=None):
        return f"http://langfuse.test/trace/{trace_id}"

    def create_score(self, **kwargs):
        self.scores.append(kwargs)

    def flush(self):
        pass

    def names(self):
        return [o.kwargs["name"] for o in self.observations]


class FakeDataset:
    """Runs the task and evaluators the way Langfuse's run_experiment would, one item at a time."""

    def __init__(self, client, name):
        self._client, self._name = client, name

    def run_experiment(self, **kwargs):
        if self._client.experiment_error:
            raise self._client.experiment_error
        results = []
        for item in self._client.datasets[self._name]:
            output = kwargs["task"](item=item)
            scores = []
            for ev in kwargs["evaluators"]:
                got = ev(input=item["input"], output=output, expected_output=item["expected_output"])
                scores += got if isinstance(got, list) else [got]
            results.append({"item": item["id"], "output": output, "scores": scores})
        run_scores = [s for ev in kwargs["run_evaluators"] for s in ev(item_results=results)]
        self._client.experiments.append({**{k: kwargs[k] for k in ("name", "run_name", "max_concurrency", "metadata")}, "results": results, "run_scores": run_scores})
        return SimpleNamespace(dataset_run_url="http://localhost:3000/runs/1")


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
    assert langfuse.names() == ["gate.check", "analyzer:mock-gitleaks", "analyzer:mock-semgrep", "ai-review", "agent:tag", "country-law", "company-and-team-policy", "eu-ai-act", "agent:aiact", "duplicate-check"]  # the mock reviewer is code, so no judge call is made
    assert langfuse.attributes == [{"trace_name": "gate.check", "session_id": result.id, "tags": ["analytics", "code"], "metadata": {"tool": "timesheet-anomaly", "version": "1.0"}, "user_id": "aiko.t"}]  # the owner, so traces filter by person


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
    assert output["verified"] == ["SKILL.md:7", "SKILL.md:9"] and output["dropped (quote not in the tool)"] == ["SKILL.md:40"]


def test_a_reviewer_s_actions_become_scores_on_the_same_trace(langfuse, parts):
    service, _, _ = parts
    result = service.check(SUBMISSIONS / "s5-cost-report-emailer")
    service.set_severity(result.id, "F1", Severity.LOW, "maria.s", "public report")
    service.review(result.id, "approved", "maria.s", "fine")
    assert [(s["trace_id"], s["name"]) for s in langfuse.scores] == [("trace-123", "scope_ok"), ("trace-123", "grounded"), ("trace-123", "scope_ok"), ("trace-123", "grounded"), ("trace-123", "agents_in_scope"), ("trace-123", "severity_changed"), ("trace-123", "reviewer_outcome")]
    by_name = {s["name"]: s for s in langfuse.scores}
    assert "egress-allowlist: High -> Low by maria.s" in by_name["severity_changed"]["value"] and by_name["severity_changed"]["comment"] == "public report"
    assert by_name["reviewer_outcome"]["value"] == "approved" and by_name["agents_in_scope"]["value"] == "in-scope" and by_name["scope_ok"]["value"] == 1.0


def test_a_langfuse_outage_never_blocks_a_check(langfuse, parts):
    langfuse.down = True
    service, store, audit = parts
    result = service.check(SUBMISSIONS / "s2-ap-vendor-sync")
    assert result.decision.tier.label == "Blocked" and "trace_id" not in checked_payload(audit, result.id)
    service.review(result.id, "rejected", "maria.s")  # scoring with no trace id is skipped too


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
    assert call.kwargs["metadata"] == {"prompt_version": "review-v2"} and call.kwargs["input"][0]["role"] == "system"
    assert call.updates[-1]["usage_details"] == {"input": 1000, "output": 200} and call.updates[-1]["cost_details"] == {"total": 0.0014}


def test_a_cache_hit_and_a_fallback_are_visible_in_the_trace(langfuse, tmp_path):
    client = FakeOpenAI([])
    service, _, _ = build_service(DATA, ":memory:", reviewer=reviewer(tmp_path, client))
    service.check(SUBMISSIONS / "s7-board-pack-summariser")
    service.check(SUBMISSIONS / "s7-board-pack-summariser")
    assert "ai-review:cache-hit" in langfuse.names() and len(client.calls) == 1
    hit = next(o for o in langfuse.observations if o.kwargs["name"] == "ai-review:cache-hit")
    assert hit.kwargs["metadata"]["prompt_version"] == "review-v2" and len(hit.kwargs["metadata"]["cache_key"]) == 64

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


def test_the_prompt_is_pushed_as_a_new_version_only_when_its_text_changes(langfuse):
    assert tracing.sync_prompt(PROMPT_NAME, SYSTEM_PROMPT, "review-v1").startswith("created: tool-gate-review version 1, label review-v1")
    assert tracing.sync_prompt(PROMPT_NAME, SYSTEM_PROMPT, "review-v1").startswith("unchanged")
    assert tracing.sync_prompt(PROMPT_NAME, SYSTEM_PROMPT + " Be brief.", "review-v2").startswith("created: tool-gate-review version 2, label review-v2")


def test_syncing_does_nothing_and_says_so_when_tracing_is_off(monkeypatch):
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    assert "tracing is off" in tracing.sync_prompt(PROMPT_NAME, SYSTEM_PROMPT, "review-v1")


def test_a_generation_links_to_the_synced_prompt_version(langfuse, tmp_path):
    tracing.sync_prompt(PROMPT_NAME, SYSTEM_PROMPT, PROMPT_VERSION)
    finding = LlmFinding(kind="purpose_mismatch", severity="high", claim="c", actual="a", file="SKILL.md", line=7, quote="Keep the employee's full name")
    service, _, _ = build_service(DATA, ":memory:", reviewer=reviewer(tmp_path, FakeOpenAI([finding])))
    service.check(SUBMISSIONS / "s8-hr-case-summariser")
    call = next(o for o in langfuse.observations if o.kwargs["name"] == "llm:review")
    assert call.kwargs["prompt"] is langfuse.prompts[(PROMPT_NAME, PROMPT_VERSION)]


def test_the_review_label_names_the_model_and_prompt_or_says_mock():
    assert review_label({}) == "mock-review-v2" and review_label({"OPENAI_API_KEY": "k", "GATE_REVIEW_MODEL": "m1"}) == "m1-review-v2"
    assert review_label({"OPENAI_API_KEY": "k"}, offline=True) == "mock-review-v2"


def test_a_traced_eval_is_one_named_run_over_the_labelled_dataset(langfuse):
    report = run_eval(DATA, trace_run="mock-review-v1-test", trace_metadata={"prompt_version": "review-v2"})
    assert report.run_url == "http://localhost:3000/runs/1"
    items = langfuse.datasets["tool-gate-labels"]
    assert len(items) == 10 and next(i for i in items if i["id"] == "s9-vendor-spend-feed")["expected_output"]["known_miss"]
    [run] = langfuse.experiments
    assert run["run_name"] == "mock-review-v1-test" and run["max_concurrency"] == 1 and run["metadata"] == {"prompt_version": "review-v2"}
    assert [(r["item"], r["output"]["tier"]) for r in run["results"]][:2] == [("s1-finance-gl-cleaner", "Tier 1"), ("s10-eu-claims-sync", "Tier 2")]
    scores = {r["item"]: {s["name"]: s["value"] for s in r["scores"] if s["name"] == "tier_correct"} for r in run["results"]}
    assert scores["s9-vendor-spend-feed"] == {"tier_correct": False} and scores["s2-ap-vendor-sync"] == {"tier_correct": True}
    summary = {s["name"]: s for s in run["run_scores"]}
    assert (summary["tiers_correct"]["comment"], summary["blocking_caught"]["comment"], summary["false_blocks"]["value"]) == ("9/10", "5/6", 0)


def test_the_traced_eval_gives_the_same_answers_as_the_plain_one(langfuse):
    plain = run_eval(DATA)
    traced = run_eval(DATA, trace_run="x")
    assert [r.model_dump() | {"total_ms": 0, "layer_ms": {}} for r in traced.rows] == [r.model_dump() | {"total_ms": 0, "layer_ms": {}} for r in plain.rows]


def test_the_eval_still_completes_when_the_run_cannot_be_recorded(langfuse):
    langfuse.experiment_error = RuntimeError("langfuse is down")
    report = run_eval(DATA, trace_run="x")
    assert report.run_url is None and len(report.rows) == 10 and report.tiers_ok == 9


def test_a_run_name_without_tracing_is_ignored(monkeypatch):
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    report = run_eval(DATA, trace_run="x")
    assert report.run_url is None and len(report.rows) == 10


def test_a_step_is_not_marked_failed_just_because_the_caller_is_handling_an_exception(langfuse):
    """Langfuse's experiment runner calls the task from inside its own except block. That must not mark our clean steps as errors."""
    try:
        raise RuntimeError("no running event loop")
    except RuntimeError:
        with tracing.span("clean step"):
            pass
    assert langfuse.observations[0].exit_args == (None, None, None)


def test_the_root_step_records_the_tool_it_is_about(langfuse, parts):
    service, _, _ = parts
    service.check(SUBMISSIONS / "s4-timesheet-anomaly")
    first = langfuse.observations[0].updates[0]["input"]
    assert first["tool"] == "timesheet-anomaly" and first["owner"] == "aiko.t" and first["regions"] == ["us", "eu", "uk"] and first["files"] == ["main.py"]
