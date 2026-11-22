import time

from gate.analyzers.base import Analyzer
from gate.models import Facts, LayerStat, Submission
from gate import tracing
from gate.observability import emit


class AnalysisPipeline:
    """Runs every applicable analyzer, times it, and merges the facts."""

    def __init__(self, analyzers: list[Analyzer]) -> None:
        self._analyzers = analyzers

    def run(self, sub: Submission) -> tuple[Facts, list[LayerStat]]:
        parts: list[Facts] = []
        stats: list[LayerStat] = []
        for analyzer in self._analyzers:
            if not analyzer.applies_to(sub):
                continue
            start = time.perf_counter()
            with tracing.span(f"analyzer:{analyzer.layer}") as step:
                facts = analyzer.analyze(sub)
                findings = sum(len(getattr(facts, name)) for name in Facts.model_fields)
                step.update(output={name: [f"{r.value} @ {r.location}" for r in getattr(facts, name)] for name in Facts.model_fields if getattr(facts, name)})
            stat = LayerStat(layer=analyzer.layer, duration_ms=round((time.perf_counter() - start) * 1000, 2), findings=findings)
            emit("layer_done", tool=sub.manifest.name, **stat.model_dump())
            parts.append(facts)
            stats.append(stat)
        return Facts.merge(parts), stats
