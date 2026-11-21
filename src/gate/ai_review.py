import json
import time
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel

from gate.citations import verify
from gate.models import AiFinding, Facts, Finding, LayerStat, Ref, Submission
from gate.observability import emit


class Reviewer(Protocol):
    """Compares what the builder claims with what the tool does. A real LLM reviewer implements this."""

    layer: str

    def review(self, sub: Submission, facts: Facts) -> list[AiFinding]: ...


class MockAiReviewer:
    """Canned findings per tool name (data/mock_ai_review.json), standing in for the LLM."""

    layer = "mock-ai-review"

    def __init__(self, responses: dict[str, list[AiFinding]]) -> None:
        self._responses = responses

    @classmethod
    def from_file(cls, path: Path) -> "MockAiReviewer":
        raw = json.loads(path.read_text())
        return cls({name: [AiFinding.model_validate(f) for f in findings] for name, findings in raw.items()})

    def review(self, sub: Submission, facts: Facts) -> list[AiFinding]:
        return self._responses.get(sub.manifest.name, [])


class AiReviewResult(BaseModel):
    findings: list[Finding]  # verified findings, ranked by the reviewer's severity
    dropped: list[AiFinding]  # citations that did not check out
    stat: LayerStat


class AiReview:
    """Runs a reviewer, then drops anything it cannot back up with a real quote."""

    def __init__(self, reviewer: Reviewer) -> None:
        self._reviewer = reviewer

    def run(self, sub: Submission, facts: Facts) -> AiReviewResult:
        start = time.perf_counter()
        verified, dropped = verify(sub, self._reviewer.review(sub, facts))
        layer = self._reviewer.layer
        findings = [
            Finding(
                rule=f"ai-{f.kind.replace('_', '-')}",
                severity=f.severity,
                message=f"claim: {f.claim} / actual: {f.actual}",
                evidence=Ref(value=f.citation.quote, location=f.citation.location, layer=layer),
            )
            for f in verified
        ]
        stat = LayerStat(layer=layer, duration_ms=round((time.perf_counter() - start) * 1000, 2), findings=len(findings))
        emit("ai_review_done", tool=sub.manifest.name, verified=len(verified), dropped=len(dropped), dropped_at=[f.citation.location for f in dropped])
        return AiReviewResult(findings=findings, dropped=dropped, stat=stat)
