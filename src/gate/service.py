import time
import uuid
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from gate.audit import AuditLog
from gate.errors import ReviewError
from gate.intake import load_submission
from gate.models import Decision, LayerStat, Manifest
from gate.pipeline import AnalysisPipeline
from gate.policy import Policy
from gate.regions import RegionPack, evaluate_regions
from gate.rules import Rule, evaluate
from gate.store import SubmissionStore


class CheckResult(BaseModel):
    id: str
    manifest: Manifest
    decision: Decision
    layers: list[LayerStat]


class GateService:
    """Submit -> analyse -> decide -> record; then a human approves or rejects."""

    def __init__(self, pipeline: AnalysisPipeline, rules: list[Rule], policy: Policy, packs: dict[str, RegionPack], store: SubmissionStore, audit: AuditLog) -> None:
        self._pipeline = pipeline
        self._rules = rules
        self._policy = policy
        self._packs = packs
        self._store = store
        self._audit = audit

    def check(self, folder: Path) -> CheckResult:
        start = time.perf_counter()
        sub = load_submission(folder)
        m = sub.manifest
        sid = uuid.uuid4().hex[:8]
        self._audit.record(sid, "submitted", {"tool": m.name, "version": m.version, "type": m.type, "language": m.language, "team": m.team})

        facts, layers = self._pipeline.run(sub)
        decision = evaluate(self._rules, m, facts, self._policy)
        decision = decision.model_copy(update={"regions": evaluate_regions(m, self._packs)})
        self._store.add(sid, m, decision)
        self._audit.record(
            sid,
            "checked",
            {
                "tool": m.name,
                "tier": decision.tier.label,
                "reasons": [r.rule for r in decision.reasons],
                "regions": {r.region: {"status": r.status, "rules": [f.rule for f in r.findings]} for r in decision.regions},
                "layers": [s.model_dump() for s in layers],
                "total_ms": round((time.perf_counter() - start) * 1000, 2),
            },
        )
        return CheckResult(id=sid, manifest=m, decision=decision, layers=layers)

    def review(self, sid: str, outcome: Literal["approved", "rejected"], reviewer: str, comment: str = "") -> None:
        item = self._store.get(sid)
        if item.status != "pending":
            raise ReviewError(f"{sid} is already {item.status}")
        if outcome == "approved" and (reason := item.decision.block_reason):
            raise ReviewError(f"{sid} is {reason}")
        self._store.set_status(sid, outcome)
        self._audit.record(sid, "reviewed", {"tool": item.manifest.name, "reviewer": reviewer, "outcome": outcome, "tier": item.decision.tier.label, "comment": comment})
