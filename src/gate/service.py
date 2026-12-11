import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from gate.agents.models import AgentCall, FixAdvice
from gate.agents.advise import AdviceAgent
from gate.agents.suite import AgentSuite
from gate.aiact import upload as ai_act
from gate.aiact.assess import Assessor
from gate.ai_review import AiReview
from gate.analyzers.data_use import model_calls, personal_tables
from gate.audit import AuditLog
from gate.errors import GateError, ReviewError
from gate.llm_review import PROMPT_VERSION, TOOLS_PROMPT_VERSION, build_messages
from gate.intake import load_submission
from gate.likes import LikeStore
from gate.models import Decision, Finding, LayerStat, Manifest, Severity, SimilarTool, SimilarVerdict, Submission
from gate import tracing
from gate.observability import bound, emit
from gate.code_rules import CodeEvidence, corroborate, evaluate_code_rules
from gate.overrides import overrides_from, overrides_from_tables, overrides_from_tags
from gate.pipeline import AnalysisPipeline
from gate.policy import Policy
from gate.regions import RegionPack, evaluate_regions
from gate.rules import RuleSet
from gate.team_policy import PolicyPack, applicable, evaluate_policies
from gate.similarity import SimilarityFinder
from gate.destinations.locate import DestinationInspector
from gate.tags.agent import TaggingAgent
from gate.store import SubmissionStore
from gate.value import Assumptions, Usage, ValueReport, build_report


class AiSummary(BaseModel):
    verified: int
    dropped: int  # findings whose quote is not in the tool
    corrected: int = 0  # verified findings whose line number was corrected from the quote
    unproven: int = 0  # findings dropped because the tool call they cite was never made or does not reproduce
    tools: int = 0  # tool calls the reviewer made (mock reviewer: the calls its canned findings cite)
    layer: str = ""  # which reviewer answered
    cached: bool = False
    tokens: int = 0
    cost_usd: float | None = None  # None: no price configured; 0.0: served from the cache


class CheckResult(BaseModel):
    id: str
    manifest: Manifest
    decision: Decision
    layers: list[LayerStat]
    ai: AiSummary | None = None  # None when the AI review is switched off


def _number(findings: list[Finding]) -> list[Finding]:
    return [f.model_copy(update={"id": f"F{i}"}) for i, f in enumerate(findings, 1)]


class GateService:
    """Submit -> analyse -> decide -> record; then a human ranks the findings and approves or rejects."""

    def __init__(self, pipeline: AnalysisPipeline, rules: RuleSet, policy: Policy, packs: dict[str, RegionPack], policies: dict[str, PolicyPack], store: SubmissionStore, audit: AuditLog, similarity: SimilarityFinder, ai: AiReview | None = None, agents: AgentSuite | None = None, assumptions: Assumptions | None = None, likes: LikeStore | None = None, tagger: TaggingAgent | None = None, destinations: DestinationInspector | None = None, assessor: Assessor | None = None, tables: dict[str, str] | None = None) -> None:
        self._pipeline = pipeline
        self._rules = rules
        self._policy = policy
        self._packs = packs
        self._policies = policies
        self._store = store
        self._audit = audit
        self._similarity = similarity
        self._ai = ai
        self._agents = agents
        self._assumptions = assumptions
        self._likes = likes
        self._tagger = tagger
        self._destinations = destinations
        self._assessor = assessor
        self._tables = tables or {}

    def similar(self, folder: Path) -> tuple[Manifest, list[SimilarTool]]:
        """Pre-push check: what is already in the catalogue? Records nothing; the builder decides what to do."""
        sub = load_submission(folder)
        found = self._similarity.find(sub, self._store.catalogue())
        emit("similar_checked", tool=sub.manifest.name, matches=[{"id": s.id, "level": s.level, "score": s.score} for s in found])
        return sub.manifest, found

    def compare(self, folder: Path) -> tuple[Manifest, list[SimilarTool], list[SimilarVerdict]]:
        """Pre-push: the similar tools, and the compare agent's read of up to 10 of them. Saves no submission."""
        sub = load_submission(folder)
        catalogue = self._store.catalogue()
        verdicts = self._agents.compare.run(sub, self._similarity.candidates(sub, catalogue), "precheck")[0] if self._agents else []
        return sub.manifest, self._similarity.find(sub, catalogue), verdicts

    def seed(self, folder: Path, reviewer: str | None = None) -> list[CheckResult]:
        """Load a folder of tools into the catalogue, approving each one that is not blocked."""
        results = []
        for tool in sorted(p for p in folder.iterdir() if p.is_dir()):
            result = self.check(tool)
            flagged = result.decision.ai_act and result.decision.ai_act.verdict.result != "not_high_risk"  # a person must sign that off, never the seeder
            if result.decision.block_reason is None and not flagged:
                self.review(result.id, "approved", reviewer or min(self._policy.people - {result.manifest.owner}), "seed catalogue")
            results.append(result)
        return results

    def check(self, folder: Path) -> CheckResult:
        sub = load_submission(folder)
        m = sub.manifest
        sid = uuid.uuid4().hex[:8]
        with tracing.trace("gate.check", session_id=sid, tags=[m.team, m.type], metadata={"tool": m.name, "version": m.version}, user_id=m.owner) as t, bound(sid):
            t.update(input={"tool": m.name, "version": m.version, "type": m.type, "language": m.language, "team": m.team, "owner": m.owner, "regions": m.regions, "purpose": m.purpose, "files": sorted(sub.files)})
            return self._check(sub, sid, t)

    def _check(self, sub: Submission, sid: str, t: tracing.Handle) -> CheckResult:
        start = time.perf_counter()
        m = sub.manifest
        trace_ref = {"trace_id": t.trace_id} if t.trace_id else {}  # links this audit row to its Langfuse trace
        self._audit.record(sid, "submitted", {"tool": m.name, "version": m.version, "type": m.type, "language": m.language, "team": m.team, **trace_ref})

        if m.value:  # a claim, recorded so a later change to it can be traced; no check reads it
            self._audit.record(sid, "value_declared", {"tool": m.name, "hours_saved_per_week": m.value.hours_saved_per_week, "users": m.value.users, "hourly_rate_chf": m.value.hourly_rate_chf})

        facts, layers = self._pipeline.run(sub)
        decision = self._rules.evaluate(m, facts, self._policy)
        findings = list(decision.findings)
        ai = None
        verified: list[Finding] = []
        if self._ai:
            review = self._ai.run(sub, facts)
            verified = review.findings
            findings += verified
            layers.append(review.stat)
            if self._agents:  # the review is an AI call too: log what it was given and answered, so the auditor can look at it
                live = not review.layer.startswith("mock")
                self._agents.log.record(
                    AgentCall(
                        submission_id=sid, agent="review", model=review.model or review.layer, prompt_version=review.prompt_version or PROMPT_VERSION, source=("cache" if review.cached else "live") if live else "mock",
                        input=build_messages(sub, tools=review.prompt_version == TOOLS_PROMPT_VERSION) if live else None, output={"findings": [f.model_dump(mode="json") for f in review.raw], "tool_calls": [c.model_dump(mode="json") for c in review.tool_calls]}, input_tokens=review.tokens, cost_usd=review.cost_usd,
                        trace_id=review.trace_id, observation_id=review.observation_id,
                    )
                )
            ai = AiSummary(verified=len(verified), dropped=len(review.dropped), unproven=len(review.unproven), tools=len(review.tool_calls), corrected=review.corrected, layer=review.layer, cached=review.cached, tokens=review.tokens, cost_usd=review.cost_usd)
        tag_result = self._tagger.run(sub, sid) if self._tagger else None
        destinations = self._destinations.inspect(sub) if self._destinations else []
        tags = corroborate(tag_result.tags, destinations) if tag_result else []
        if tag_result:
            self._audit.record(sid, "tags_verified", {"tool": m.name, "tags": [{"tag": t.tag, "attr": t.attr, "location": t.citation.location, "corroborated_by": t.corroborated_by} for t in tags], "dropped_quote": tag_result.dropped_quote, "off_vocabulary": tag_result.off_vocabulary, "coverage": tag_result.coverage, "tokens": tag_result.tokens, "cost_usd": tag_result.cost_usd})
        if self._destinations:
            self._audit.record(sid, "destinations_found", {"tool": m.name, "destinations": [{"host": d.host, "kind": d.kind, "region": d.region, "how": d.how, "location": d.location} for d in destinations]})  # hosts only: never a user name or password
        evidence = CodeEvidence(tags, destinations, tag_result.partial if tag_result else False, tag_result.coverage if tag_result else "")
        calls, tables = model_calls(sub), personal_tables(sub, self._tables)  # plain text matching on the code, no model
        overrides = overrides_from(verified) + overrides_from_tags(tags) + overrides_from_tables(tables)  # facts the tool's own code contradicts
        for override in overrides:
            self._audit.record(sid, "fact_overridden", {"tool": m.name, "field": override.field, "location": override.location, "rule": override.rule})
        with tracing.span("country-law") as step:
            law = self._after_overrides(m, overrides, lambda x: evaluate_regions(x, self._packs) + evaluate_code_rules(x, self._packs, evidence)[0])
            final = m
            for override in overrides:
                final = override.apply(final)
            unverified = evaluate_code_rules(final, self._packs, evidence)[1]
            step.update(output={"regions": m.regions, "rules": [f.rule for f in law]})
        with tracing.span("company-and-team-policy") as step:
            policy = self._after_overrides(m, overrides, lambda x: evaluate_policies(x, facts, self._policies))
            step.update(output={"applied": [p.name for p in applicable(m.team, self._policies)], "rules": [f.rule for f in policy]})
        findings += law + policy
        record, note = None, ""
        if self._assessor:
            run, why = ai_act.applies(m, self._assessor, tags, calls, tables)
            note = why
            if run:
                with tracing.span("eu-ai-act") as step:
                    record = ai_act.assess_tool(m, self._assessor, tags, sid)
                    step.update(output={"result": record.verdict.result, "basis": record.verdict.basis, "source": record.source})
                findings += ai_act.findings(record)
            self._audit.record(sid, "ai_act", {"tool": m.name, "applies": run, "why": why, "record": record.model_dump(mode="json") if record else None})
        with tracing.span("duplicate-check") as step:
            similar = self._similarity.find(sub, self._store.catalogue())
            step.update(output=[{"name": x.name, "level": x.level, "score": x.score} for x in similar])
        compare: list[SimilarVerdict] = []
        if self._agents:
            compare, _ = self._agents.compare.run(sub, self._similarity.candidates(sub, self._store.catalogue()), sid)
        audited = self._agents.judge.audit(sub, sid, trace_id=t.trace_id) if self._agents else []
        decision = decision.model_copy(
            update={
                "findings": _number(findings),
                "regions": m.regions,
                "similar": similar,
                "compare": compare,
                "ai_layer": ai.layer if ai and review.answered else None,
                "tags": tags,
                "destinations": destinations,
                "unverified": unverified,
                "tag_coverage": tag_result.coverage if tag_result else None,
                "policies": [p.name for p in applicable(m.team, self._policies)],
                "ai_act": record,
                "ai_act_note": note,
                "model_calls": calls,
                "personal_tables": tables,
                "trace_id": t.trace_id,
            }
        )

        self._store.add(sid, m, decision, sub.files)
        self._audit.record(
            sid,
            "checked",
            {
                "tool": m.name,
                "tier": decision.tier.label,
                "findings": [{"id": f.id, "rule": f.rule, "severity": f.severity.label, "region": f.region} for f in decision.findings],
                "regions": {r: decision.region_status(r) for r in decision.regions},
                "checks": {c.name: c.status for c in decision.checks()},
                "unverified": [{"region": u.region, "rule": u.rule, "message": u.message} for u in unverified],
                "similar": [{"id": t.id, "level": t.level, "score": t.score} for t in similar],
                "compare": [{"name": v.name, "verdict": v.verdict, "recommendation": v.recommendation} for v in compare],
                "agent_audit": {c.agent: c.audit.status for c in audited},
                "ai": ai.model_dump() if ai else None,
                "layers": [s.model_dump() for s in layers],
                "total_ms": round((time.perf_counter() - start) * 1000, 2),
                **trace_ref,
            },
        )
        t.update(output={"decision": decision.summary(), "checks": {c.name: c.status for c in decision.checks()}, "findings": [f"{f.id} {f.severity.label} {f.rule}" for f in decision.findings]})
        return CheckResult(id=sid, manifest=m, decision=decision, layers=layers, ai=ai)

    @staticmethod
    def _after_overrides(manifest: Manifest, overrides: list, evaluate: Callable[[Manifest], list[Finding]]) -> list[Finding]:
        """Findings from the declaration, then again after each AI-verified correction. New findings are tagged with the code line that caused them."""
        findings = evaluate(manifest)
        known = {(f.region, f.rule) for f in findings}
        current = manifest
        for override in overrides:
            current = override.apply(current)
            for f in evaluate(current):
                if (f.region, f.rule) not in known:
                    known.add((f.region, f.rule))
                    findings.append(f.model_copy(update={"triggered_by": f"AI-verified code fact @ {override.location}"}))
        return findings

    def value(self, usage: dict[str, Usage] | None = None) -> ValueReport:
        """What the gate and its tools save: builders' claims plus the review time the checks replaced. Reads only; changes nothing."""
        if self._assumptions is None:
            raise GateError("no value assumptions are loaded (data/value_assumptions.json)")
        items = self._store.all()
        approved_at = {e["submission_id"]: e["ts"] for e in self._audit.events() if e["event"] == "reviewed" and e["payload"].get("outcome") == "approved"}
        costs = {i.id: sum(c.cost_usd or 0 for c in self._agents.log.calls(i.id)) for i in items} if self._agents else {}
        return build_report(items, self._assumptions, usage, approved_at, costs, likes=self._likes.counts() if self._likes else None)

    def like(self, sid: str, person: str) -> int:
        """A colleague says this tool helped. Only approved tools, only people on the roster, and never your own tool. Returns the new count."""
        item, likes = self._store.get(sid), self._need_likes()
        if item.status != "approved":
            raise GateError(f"{item.manifest.name} is not approved yet, so it cannot be liked")
        if person not in self._policy.people:
            raise GateError(f"{person} is not in the org roster")
        if person == item.manifest.owner:
            raise GateError("you cannot like your own tool")
        if likes.add(sid, person):
            self._audit.record(sid, "liked", {"tool": item.manifest.name, "by": person})
        return len(likes.by(sid))

    def unlike(self, sid: str, person: str) -> int:
        item, likes = self._store.get(sid), self._need_likes()
        if likes.remove(sid, person):
            self._audit.record(sid, "unliked", {"tool": item.manifest.name, "by": person})
        return len(likes.by(sid))

    def liked_by(self, sid: str) -> list[str]:
        return self._need_likes().by(sid)

    def _need_likes(self) -> LikeStore:
        if self._likes is None:
            raise GateError("likes are not set up")
        return self._likes

    def advise(self, sid: str) -> FixAdvice:
        """Ask the fix agent how to fix this tool's problems. Guidance for the person; it changes nothing."""
        if not self._agents:
            raise GateError("the AI agents are switched off")
        item = self._store.get(sid)
        sub = Submission(manifest=item.manifest, files=item.files)
        m = item.manifest
        # Its own trace, in the same Langfuse session as the check: the advice, its audit and their scores all live together.
        with tracing.trace("gate.advise", session_id=sid, tags=[m.team, m.type], metadata={"tool": m.name, "version": m.version}, user_id=m.owner) as t, bound(sid):
            t.update(input={"tool": m.name, "findings": [f.id for f in item.decision.findings if f.severity >= Severity.MEDIUM]})
            advice = self._agents.advise.run(sub, item.decision, sid)
            fix = self._agents.log.latest(sid, "fix")
            audited = self._agents.judge.audit(sub, sid, trace_id=t.trace_id, only=[fix]) if fix else []
            t.update(output={"steps": len(advice.steps), "source": advice.source, "audit": [c.audit.status for c in audited]})
            return advice

    def agent_calls(self, sid: str) -> list[AgentCall]:
        """Every AI call made for this submission, with the auditor's verdict on each."""
        return self._agents.log.calls(sid) if self._agents else []

    def advice(self, sid: str) -> FixAdvice | None:
        """The fix advice already asked for, if any."""
        call = self._agents.log.latest(sid, "fix") if self._agents else None
        return AdviceAgent.from_call(call, self._store.get(sid).decision) if call else None

    def _independent(self, person: str, item) -> None:
        """Lowering a finding or approving a tool needs a person on the roster who did not build it."""
        if person not in self._policy.people:
            raise ReviewError(f"{person} is not in the org roster")
        if person == item.manifest.owner:
            raise ReviewError(f"{person} owns {item.manifest.name}, so someone else has to decide")

    def set_severity(self, sid: str, finding_id: str, severity: Severity, reviewer: str, reason: str) -> Decision:
        """The reviewer's call: re-rank one finding. Always logged with a reason."""
        item = self._store.get(sid)
        if item.status != "pending":
            raise ReviewError(f"{sid} is already {item.status}")
        if not reason.strip():
            raise ReviewError("a reason is required to change a severity")
        self._independent(reviewer, item)
        finding = next((f for f in item.decision.findings if f.id == finding_id), None)
        if finding is None:
            raise ReviewError(f"{sid} has no finding {finding_id}")
        updated = [f.model_copy(update={"severity": severity}) if f.id == finding_id else f for f in item.decision.findings]
        decision = item.decision.model_copy(update={"findings": updated})
        self._store.update_decision(sid, decision)
        self._audit.record(
            sid,
            "severity_changed",
            {"tool": item.manifest.name, "finding": finding_id, "rule": finding.rule, "from": finding.severity.label, "to": severity.label, "reviewer": reviewer, "reason": reason, "tier": decision.tier.label},
        )
        tracing.score(item.decision.trace_id, "severity_changed", f"{finding.rule}: {finding.severity.label} -> {severity.label} by {reviewer}", data_type="TEXT", comment=reason)
        return decision

    def review(self, sid: str, outcome: Literal["approved", "rejected"], reviewer: str, comment: str = "") -> None:
        item = self._store.get(sid)
        if item.status != "pending":
            raise ReviewError(f"{sid} is already {item.status}")
        if outcome == "approved":
            self._independent(reviewer, item)
        elif reviewer not in self._policy.people:
            raise ReviewError(f"{reviewer} is not in the org roster")
        if outcome == "approved" and (reason := item.decision.block_reason):
            raise ReviewError(f"{sid} is {reason}")
        record, signed = item.decision.ai_act, None
        if outcome == "approved" and record and record.verdict.result != "not_high_risk":
            if not self._assessor:
                raise ReviewError(f"{sid} was flagged by the EU AI Act check, which is switched off, so it cannot be signed off")
            try:
                signed = self._assessor.sign_off(record, reviewer, record.verdict.result, comment)
            except ValueError as exc:
                raise ReviewError(f"{sid} cannot be approved under the EU AI Act ({record.verdict.result.replace('_', ' ')}): {exc}") from exc
        if not self._store.set_status(sid, outcome):
            raise ReviewError(f"{sid} was decided by someone else a moment ago")
        if signed:
            self._store.update_decision(sid, item.decision.model_copy(update={"ai_act": signed}))
            self._audit.record(sid, "ai_act_signed_off", {"tool": item.manifest.name, "reviewer": reviewer, "result": record.verdict.result, "reason": comment.strip()})
        self._audit.record(sid, "reviewed", {"tool": item.manifest.name, "reviewer": reviewer, "outcome": outcome, "tier": item.decision.tier.label, "comment": comment})
        tracing.score(item.decision.trace_id, "reviewer_outcome", outcome, comment=f"{reviewer}: {comment}" if comment else reviewer)
