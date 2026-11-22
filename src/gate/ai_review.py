import json
import time
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel

from gate import tracing
from gate.citations import verify
from gate.models import AiFinding, Facts, Finding, LayerStat, Ref, Submission
from gate.observability import emit


class ReviewResponse(BaseModel):
    """What a reviewer returns: its findings, and what producing them cost."""

    findings: list[AiFinding]
    layer: str  # which reviewer produced it, e.g. mock-ai-review or openai-review
    model: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = None  # None when no price is configured; 0.0 when served from the cache
    cache_hit: bool = False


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
        return ReviewResponse(findings=self._responses.get(sub.manifest.name, []), layer="mock-ai-review")


class AiReviewResult(BaseModel):
    findings: list[Finding]  # verified findings, ranked by the reviewer's severity
    dropped: list[AiFinding]  # quotes that are not in the tool
    corrected: int = 0  # verified findings whose line number the model got wrong
    raw: list[AiFinding] = []  # exactly what the reviewer returned, before verification
    model: str = ""
    trace_id: str | None = None
    observation_id: str | None = None
    stat: LayerStat
    layer: str
    cached: bool
    tokens: int
    cost_usd: float | None


class AiReview:
    """Runs a reviewer, then drops anything it cannot back up with a real quote."""

    def __init__(self, reviewer: Reviewer) -> None:
        self._reviewer = reviewer

    def run(self, sub: Submission, facts: Facts) -> AiReviewResult:
        start = time.perf_counter()
        with tracing.span("ai-review") as step:
            response = self._reviewer.review(sub, facts)
            verified, dropped = verify(sub, response.findings)
            layer = response.layer
            step.update(
                output={"reviewer": layer, "model": response.model, "cached": response.cache_hit, "verified": [f.citation.location for f in verified], "line corrected (model said)": {f.citation.location: f.citation.reported_location for f in verified if f.citation.reported_location}, "dropped (quote not in the tool)": [f.citation.location for f in dropped]},
                metadata={"tokens": response.input_tokens + response.output_tokens, "cost_usd": response.cost_usd},
            )
        findings = [
            Finding(
                check="ai",
                rule=f"ai-{f.kind.replace('_', '-')}",
                severity=f.severity,
                message=f"claim: {f.claim} / actual: {f.actual}",
                evidence=Ref(value=f.citation.quote, location=f.citation.location, layer=layer),
            )
            for f in verified
        ]
        stat = LayerStat(layer=layer, duration_ms=round((time.perf_counter() - start) * 1000, 2), findings=len(findings))
        tokens = response.input_tokens + response.output_tokens
        emit("ai_review_done", tool=sub.manifest.name, layer=layer, model=response.model, cached=response.cache_hit, tokens=tokens, cost_usd=response.cost_usd, verified=len(verified), dropped=len(dropped), dropped_at=[f.citation.location for f in dropped], line_corrected=[f"{f.citation.reported_location} -> {f.citation.location}" for f in verified if f.citation.reported_location])
        return AiReviewResult(findings=findings, dropped=dropped, corrected=sum(1 for f in verified if f.citation.reported_location), raw=list(response.findings), model=response.model, trace_id=step.trace_id, observation_id=step.observation_id, stat=stat, layer=layer, cached=response.cache_hit, tokens=tokens, cost_usd=response.cost_usd)
