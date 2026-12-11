import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, Field

from gate import tracing
from gate.citations import verify
from gate.models import AiFinding, Facts, Finding, LayerStat, Ref, Submission
from gate.observability import emit
from gate.tools.toolbox import ToolBox, ToolCall


class ReviewResponse(BaseModel):
    """What a reviewer returns: its findings, and what producing them cost."""

    findings: list[AiFinding]
    layer: str  # which reviewer produced it, e.g. mock-ai-review or openai-review
    model: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = None  # None when no price is configured; 0.0 when served from the cache
    cache_hit: bool = False
    tool_calls: list[ToolCall] = Field(default_factory=list)  # every tool the reviewer called, with what came back
    prompt_version: str = ""  # empty: the plain review prompt
    answered: bool = True  # False: the offline stand-in has nothing for this tool, so nobody looked


class Reviewer(Protocol):
    """Compares what the builder claims with what the tool does. A real LLM reviewer implements this."""

    def review(self, sub: Submission, facts: Facts) -> ReviewResponse: ...


class MockAiReviewer:
    """Canned findings per tool name (data/mock_ai_review.json), standing in for the LLM."""

    def __init__(self, responses: dict[str, list[AiFinding]]) -> None:
        self._responses = responses

    @classmethod
    def from_file(cls, path: Path) -> "MockAiReviewer":
        raw = json.loads(path.read_text())
        return cls({name: [AiFinding.model_validate(f) for f in findings] for name, findings in raw.items()})

    def review(self, sub: Submission, facts: Facts) -> ReviewResponse:
        return ReviewResponse(findings=self._responses.get(sub.manifest.name, []), layer="mock-ai-review", answered=sub.manifest.name in self._responses)


class AiReviewResult(BaseModel):
    findings: list[Finding]  # verified findings, ranked by the reviewer's severity
    dropped: list[AiFinding]  # quotes that are not in the tool
    unproven: list[AiFinding] = []  # findings that cite a tool call which was never made or does not reproduce
    tool_calls: list[ToolCall] = []  # the tools the reviewer used (for the mock reviewer: the calls its canned findings cite, run for real)
    prompt_version: str = ""
    corrected: int = 0  # verified findings whose line number the model got wrong
    raw: list[AiFinding] = []  # exactly what the reviewer returned, before verification
    model: str = ""
    trace_id: str | None = None
    observation_id: str | None = None
    stat: LayerStat
    layer: str
    answered: bool = True
    cached: bool
    tokens: int
    cost_usd: float | None


class AiReview:
    """Runs a reviewer, then drops anything it cannot back up with a real quote."""

    def __init__(self, reviewer: Reviewer, toolbox: Callable[[Submission, Facts], ToolBox] | None = None) -> None:
        self._reviewer = reviewer
        self._toolbox = toolbox

    def _prove(self, sub: Submission, facts: Facts, verified: list[AiFinding], response: ReviewResponse) -> tuple[list[AiFinding], list[AiFinding], list[ToolCall]]:
        """A finding that cites tool calls must be backed by them: the call has to exist, and running it again has to give the same answer.
        A live reviewer's calls must be in its own transcript (it cannot invent one); the mock reviewer's canned citations are run here, so they are scripted but real."""
        if self._toolbox is None or not any(f.evidence for f in verified):
            return verified, [], response.tool_calls
        box = self._toolbox(sub, facts)
        key = lambda c: (c.name, json.dumps(c.args, sort_keys=True))  # noqa: E731
        made = {key(c): c for c in response.tool_calls}
        scripted = response.layer.startswith("mock")
        proven: list[AiFinding] = []
        unproven: list[AiFinding] = []
        replayed: dict[tuple, ToolCall] = {}
        for f in verified:
            ok = True
            for ref in f.evidence:
                call = box.replay(ref.tool, ref.args)
                theirs = made.get(key(call))
                if not call.ok or (not scripted and (theirs is None or theirs.output != call.output)):
                    ok = False
                else:
                    replayed[key(call)] = call
            (proven if ok else unproven).append(f)
        return proven, unproven, response.tool_calls or list(replayed.values())

    def run(self, sub: Submission, facts: Facts) -> AiReviewResult:
        start = time.perf_counter()
        with tracing.span("ai-review") as step:
            response = self._reviewer.review(sub, facts)
            verified, dropped = verify(sub, response.findings)
            verified, unproven, tool_calls = self._prove(sub, facts, verified, response)
            layer = response.layer
            step.update(
                output={"reviewer": layer, "model": response.model, "cached": response.cache_hit, "verified": [f.citation.location for f in verified], "line corrected (model said)": {f.citation.location: f.citation.reported_location for f in verified if f.citation.reported_location}, "dropped (quote not in the tool)": [f.citation.location for f in dropped], "dropped (tool evidence not proven)": [f.citation.location for f in unproven], "tools used": [f"{c.name}: {c.output.get('summary', '')}" for c in tool_calls]},
                metadata={"tokens": response.input_tokens + response.output_tokens, "cost_usd": response.cost_usd},
            )
        findings = [
            Finding(
                check="ai",
                rule=f"ai-{f.kind.replace('_', '-')}",
                severity=f.severity,
                message=f"claim: {f.claim} / actual: {f.actual}",
                evidence=Ref(value=f.citation.quote, location=f.citation.location, layer=layer),
                proven_by=sorted({r.tool for r in f.evidence}),
            )
            for f in verified
        ]
        stat = LayerStat(layer=layer, duration_ms=round((time.perf_counter() - start) * 1000, 2), findings=len(findings))
        tokens = response.input_tokens + response.output_tokens
        emit("ai_review_done", tool=sub.manifest.name, layer=layer, model=response.model, cached=response.cache_hit, tokens=tokens, cost_usd=response.cost_usd, verified=len(verified), dropped=len(dropped), unproven=len(unproven), tool_calls=len(tool_calls), dropped_at=[f.citation.location for f in dropped], line_corrected=[f"{f.citation.reported_location} -> {f.citation.location}" for f in verified if f.citation.reported_location])
        return AiReviewResult(findings=findings, dropped=dropped, unproven=unproven, tool_calls=tool_calls, prompt_version=response.prompt_version, corrected=sum(1 for f in verified if f.citation.reported_location), raw=list(response.findings), model=response.model, trace_id=step.trace_id, observation_id=step.observation_id, stat=stat, layer=layer, answered=response.answered, cached=response.cache_hit, tokens=tokens, cost_usd=response.cost_usd)
