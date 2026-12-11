import hashlib
import json
import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from gate import tracing
from gate.analyzers.secrets import redact
from gate.agents.log import AgentLog
from gate.agents.models import AgentCall
from gate.llm_review import DEFAULT_MODEL, _prices
from gate.observability import emit


@dataclass(frozen=True)
class AgentSpec:
    """One agent: its name, its prompt (name and version in Langfuse), and its system prompt."""

    name: str  # compare, fix or audit
    prompt_name: str
    version: str
    system: str


@dataclass
class AgentOutcome:
    parsed: BaseModel
    source: Literal["live", "cache", "mock"]
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = None
    messages: list[dict] | None = None
    trace_id: str | None = None
    observation_id: str | None = None
    call: AgentCall | None = None  # the logged row, when there is a log


class AgentRunner:
    """One structured AI call: disk cache, then OpenAI if live, then the mock. Traced and logged, like the AI review."""

    def __init__(self, cache_dir: Path, model: str, prices: tuple[float, float] | None = None, live: bool = False, client: Any = None, log: AgentLog | None = None) -> None:
        self._dir = cache_dir
        self.model = model
        self._prices = prices
        self.live = live
        self._client = client
        self._log = log

    def with_log(self, log: AgentLog) -> "AgentRunner":
        return AgentRunner(self._dir, self.model, self._prices, self.live, self._client, log)

    def run(self, spec: AgentSpec, user: str, schema: type[BaseModel], mock: Callable[[], BaseModel], submission_id: str, model: str | None = None) -> AgentOutcome:
        model = model or self.model
        messages = [{"role": "system", "content": spec.system}, {"role": "user", "content": user}]
        key = hashlib.sha256(json.dumps([spec.name, spec.version, model, messages], sort_keys=True).encode()).hexdigest()
        messages = [messages[0], {"role": "user", "content": redact(user)}]  # what is sent and logged; the key above stays the same, so cached answers still replay
        with tracing.span(f"agent:{spec.name}", metadata={"prompt_version": spec.version, "model": model}) as step:
            outcome = self._answer(spec, model, messages, schema, mock, self._dir / f"{spec.name}-{key}.json", step)
            step.update(output={"source": outcome.source, "model": outcome.model, "tokens": outcome.input_tokens + outcome.output_tokens})
            outcome.trace_id = outcome.trace_id or step.trace_id
            outcome.observation_id = outcome.observation_id or step.observation_id
        if self._log:
            outcome.call = self._log.record(
                AgentCall(
                    submission_id=submission_id, agent=spec.name, model=outcome.model, prompt_version=spec.version, source=outcome.source, input=messages,
                    output=outcome.parsed.model_dump(mode="json"), input_tokens=outcome.input_tokens, output_tokens=outcome.output_tokens, cost_usd=outcome.cost_usd,
                    trace_id=outcome.trace_id, observation_id=outcome.observation_id,
                )
            )
        emit("agent_call", agent=spec.name, source=outcome.source, model=outcome.model, tokens=outcome.input_tokens + outcome.output_tokens, cost_usd=outcome.cost_usd)
        return outcome

    def _answer(self, spec: AgentSpec, model: str, messages: list[dict], schema: type[BaseModel], mock: Callable[[], BaseModel], path: Path, step: tracing.Handle) -> AgentOutcome:
        if path.exists():
            cached = json.loads(path.read_text())
            return AgentOutcome(schema.model_validate(cached["parsed"]), "cache", cached["model"], cached.get("input_tokens", 0), cached.get("output_tokens", 0), 0.0, messages)
        if self.live:
            try:
                return self._live(spec, model, messages, schema, path)
            except Exception as exc:  # any live failure: say so and fall back, never crash the gate
                emit("agent_fallback", agent=spec.name, error=f"{type(exc).__name__}: {exc}")
                step.update(level="WARNING", status_message=f"fell back to the mock: {type(exc).__name__}: {exc}")
        return AgentOutcome(mock(), "mock", "mock", messages=messages)

    def _live(self, spec: AgentSpec, model: str, messages: list[dict], schema: type[BaseModel], path: Path) -> AgentOutcome:
        if self._client is None:
            import openai

            self._client = openai.OpenAI()
        with tracing.span(f"llm:{spec.name}", as_type="generation", model=model, input=messages, metadata={"prompt_version": spec.version}, prompt=tracing.prompt_ref(spec.prompt_name, spec.version)) as call:
            completion = self._client.chat.completions.parse(model=model, messages=messages, response_format=schema)
            message = completion.choices[0].message
            if message.parsed is None:
                raise RuntimeError(f"no usable answer from {model}: {message.refusal or completion.choices[0].finish_reason}")
            usage = completion.usage
            tokens_in, tokens_out = (usage.prompt_tokens, usage.completion_tokens) if usage else (0, 0)
            cost = round((tokens_in * self._prices[0] + tokens_out * self._prices[1]) / 1_000_000, 6) if self._prices else None
            call.update(output=message.parsed.model_dump(mode="json"), usage_details={"input": tokens_in, "output": tokens_out}, cost_details={"total": cost} if cost is not None else None)
        self._dir.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"parsed": message.parsed.model_dump(mode="json"), "model": model, "input_tokens": tokens_in, "output_tokens": tokens_out}, indent=2))
        return AgentOutcome(message.parsed, "live", model, tokens_in, tokens_out, cost, messages, call.trace_id, call.observation_id)


def make_runner(data_dir: Path, *, offline: bool = False, env: Mapping[str, str] = os.environ, cache_dir: Path | None = None, client: Any = None, log: AgentLog | None = None) -> AgentRunner:
    """Live OpenAI only when a key is set and --offline is not; otherwise cached answers, then the mock."""
    model = env.get("GATE_REVIEW_MODEL") or DEFAULT_MODEL
    live = bool(env.get("OPENAI_API_KEY")) and not offline
    return AgentRunner((cache_dir or Path(env.get("GATE_CACHE_DIR") or data_dir.parent / "cache")) / "agents", model, _prices(env), live, client, log)
