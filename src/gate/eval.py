import json
import time
from collections import defaultdict
from pathlib import Path

from pydantic import BaseModel, Field

from gate import tracing
from gate.agents.runner import AgentRunner
from gate.ai_review import Reviewer
from gate.app import build_service
from gate.models import Severity
from gate.service import CheckResult

KNOWN_LIMITATIONS = [  # known but not tested here: the failure table only holds cases a command reproduces
    "The secret and code scanners are regex stand-ins for gitleaks and Semgrep: they see only web addresses written out on the call line.",
    "Duplicate-check cut-offs were tuned by eye on a 5-tool seed catalogue; they need recalibrating on real tools.",
    "Country rule packs are drafts: not signed off by Legal, and the UK automated-decision rule comes from law-firm summaries.",
    "No sandbox run yet, so a tool's real network behaviour is never observed.",
]


class Label(BaseModel):
    """What the gate should say about one submission. Never edited to fit the output."""

    tier: str
    regions: dict[str, str] = Field(default_factory=dict)  # expected status per region
    similar: str | None = None  # expected top duplicate in the catalogue
    known_miss: str | None = None  # a miss we expect today, and why


def load_labels(path: Path) -> dict[str, Label]:
    raw = json.loads(path.read_text())
    return {name: Label(tier=v) if isinstance(v, str) else Label.model_validate(v) for name, v in raw.items()}


class RegionRow(BaseModel):
    region: str
    expected: str | None
    actual: str

    @property
    def ok(self) -> bool:
        return self.expected is None or self.expected == self.actual


class EvalRow(BaseModel):
    name: str
    expected_tier: str
    actual_tier: str
    known_miss: str | None
    caught_by: list[str]  # layers behind the blocking findings
    regions: list[RegionRow]
    similar_expected: str | None
    similar_actual: str | None
    ai_verified: int
    ai_dropped: int
    ai_layer: str | None = None
    ai_cached: bool = False
    ai_tokens: int = 0
    ai_cost_usd: float | None = None
    ai_corrected: int = 0  # verified findings whose line number the model got wrong
    ai_unproven: int = 0  # findings dropped because the tool call they cite was never made or does not reproduce
    ai_tool_calls: int = 0  # tool calls the reviewer made
    tags_found: list[tuple[str, str, int]] = []  # (tag, file, line) the tagger reported and the gate verified
    tags_expected: list[tuple[str, str, int]] | None = None  # None: this tool has no hand labels
    tags_real_model: bool = False  # the tags came from a model (live or cache), not from the canned mock
    total_ms: float
    layer_ms: dict[str, float]

    @property
    def tier_ok(self) -> bool:
        return self.expected_tier == self.actual_tier

    @property
    def similar_ok(self) -> bool | None:
        return None if self.similar_expected is None else self.similar_expected == self.similar_actual

    @property
    def ok(self) -> bool:
        return self.tier_ok and all(r.ok for r in self.regions) and self.similar_ok is not False

    @property
    def should_block(self) -> bool:
        return self.expected_tier == "Blocked"

    @property
    def ai_is_model(self) -> bool:
        """True when a real model answered (live or replayed from cache). The mock reviewer's canned findings, with its planted bad citation, say nothing about a model."""
        return bool(self.ai_layer) and not self.ai_layer.startswith("mock")


class TagQuality(BaseModel):
    """Tag precision and recall against hand labels. Real-model runs only: the mock's canned tags would make this circular."""

    tools: int
    found: int  # tags the model reported (after the quote check)
    expected: int  # tags the hand labels say are there
    correct: int  # reported tags that match a label
    recalled: int  # labelled tags the model reported

    @property
    def precision(self) -> float:
        return self.correct / self.found if self.found else 1.0

    @property
    def recall(self) -> float:
        return self.recalled / self.expected if self.expected else 1.0


def _same(a: tuple[str, str, int], b: tuple[str, str, int]) -> bool:
    return a[0] == b[0] and a[1] == b[1] and abs(a[2] - b[2]) <= 2


class AiQuality(BaseModel):
    """What happened to the findings a real model proposed. proposed = verified + dropped + unproven."""

    tools: int
    verified: int
    dropped: int
    unproven: int
    corrected: int
    tool_calls: int

    @property
    def proposed(self) -> int:
        return self.verified + self.dropped + self.unproven

    @property
    def drop_rate(self) -> float:
        return self.dropped / self.proposed if self.proposed else 0.0


class EvalReport(BaseModel):
    rows: list[EvalRow]
    run_url: str | None = None  # the Langfuse run, when the eval was traced
    # The catalogue tools reviewed to seed the catalogue are AI calls too. They are not graded, but they cost tokens and money,
    # so spend totals must include them or a live run looks cheaper than it was.
    seed_reviews: int = 0
    seed_tokens: int = 0
    seed_cost_usd: float | None = None
    seed_tool_calls: int = 0

    @property
    def tiers_ok(self) -> int:
        return sum(r.tier_ok for r in self.rows)

    @property
    def blocking(self) -> tuple[int, int]:
        should = [r for r in self.rows if r.should_block]
        return sum(r.actual_tier == "Blocked" for r in should), len(should)

    @property
    def false_blocks(self) -> list[str]:
        return [r.name for r in self.rows if not r.should_block and r.actual_tier == "Blocked"]

    @property
    def region_checks(self) -> tuple[int, int]:
        checked = [g for r in self.rows for g in r.regions if g.expected is not None]
        return sum(g.ok for g in checked), len(checked)

    @property
    def duplicate_checks(self) -> tuple[int, int]:
        checked = [r for r in self.rows if r.similar_ok is not None]
        return sum(bool(r.similar_ok) for r in checked), len(checked)

    @property
    def ai_totals(self) -> tuple[int, int]:
        return sum(r.ai_verified for r in self.rows), sum(r.ai_dropped for r in self.rows)

    @property
    def ai_quality(self) -> "AiQuality | None":
        """How often the model's findings survive verification. Only real-model rows count; None when there are none."""
        rows = [r for r in self.rows if r.ai_is_model]
        if not rows:
            return None
        return AiQuality(
            tools=len(rows),
            verified=sum(r.ai_verified for r in rows),
            dropped=sum(r.ai_dropped for r in rows),
            unproven=sum(r.ai_unproven for r in rows),
            corrected=sum(r.ai_corrected for r in rows),
            tool_calls=sum(r.ai_tool_calls for r in rows),
        )

    @property
    def reviewers(self) -> str:
        counts: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        for r in self.rows:
            if r.ai_layer:
                counts[r.ai_layer][0] += 1
                counts[r.ai_layer][1] += r.ai_cached
        return ", ".join(f"{layer} x{n}" + (f" ({cached} from cache)" if cached else "") for layer, (n, cached) in counts.items()) or "off"

    @property
    def ai_cost(self) -> str:
        tokens = sum(r.ai_tokens for r in self.rows)
        costs = [r.ai_cost_usd for r in self.rows if r.ai_cost_usd is not None]
        if not tokens:
            return "$0 (mock or cache)"
        if len(costs) < sum(1 for r in self.rows if r.ai_layer) :
            return f"{tokens:,} tokens; price not set (GATE_REVIEW_PRICE_IN/OUT)"
        return f"${sum(costs):.4f} total, ${max(costs):.4f} max per submission ({tokens:,} tokens)"

    @property
    def layer_ms(self) -> dict[str, float]:
        totals: dict[str, float] = defaultdict(float)
        for r in self.rows:
            for layer, ms in r.layer_ms.items():
                totals[layer] += ms
        return {layer: round(ms, 2) for layer, ms in totals.items()}

    @property
    def total_ms(self) -> float:
        return round(sum(r.total_ms for r in self.rows), 1)

    @property
    def failures(self) -> list[EvalRow]:
        return [r for r in self.rows if not r.ok]

    @property
    def tag_quality(self) -> "TagQuality | None":
        rows = [r for r in self.rows if r.tags_real_model and r.tags_expected is not None]
        if not rows:
            return None
        return TagQuality(
            tools=len(rows),
            found=sum(len(r.tags_found) for r in rows),
            expected=sum(len(r.tags_expected or []) for r in rows),
            correct=sum(1 for r in rows for f in r.tags_found if any(_same(f, x) for x in r.tags_expected or [])),
            recalled=sum(1 for r in rows for x in r.tags_expected or [] if any(_same(f, x) for f in r.tags_found)),
        )

    def _quality_lines(self) -> list[tuple[str, str]]:
        t = self.tag_quality
        tag_lines = [("Behaviour tags (real model)", "n/a: no real-model tags in this run")] if t is None else [
            ("Behaviour tag precision (real model)", f"{t.correct}/{t.found} = {t.precision:.0%} over {t.tools} labelled tools"),
            ("Behaviour tag recall (real model)", f"{t.recalled}/{t.expected} = {t.recall:.0%}"),
        ]
        return self._ai_lines() + tag_lines

    def _ai_lines(self) -> list[tuple[str, str]]:
        q = self.ai_quality
        if q is None:
            return [("AI findings lost in verification (real model)", "n/a: no real-model answers in this run")]
        return [
            ("AI findings proposed (real model)", f"{q.proposed} across {q.tools} tools"),
            ("AI drop rate: quote not in the tool", f"{q.dropped}/{q.proposed} = {q.drop_rate:.0%}" if q.proposed else "n/a"),
            ("AI findings with a corrected line number", f"{q.corrected}/{q.verified}" if q.verified else "n/a"),
            ("AI findings lost: tool evidence not reproduced", str(q.unproven)),
            ("AI tool calls made", str(q.tool_calls)),
        ]

    def scorecard(self) -> list[tuple[str, str]]:
        caught, should = self.blocking
        regions_ok, regions_n = self.region_checks
        dup_ok, dup_n = self.duplicate_checks
        verified, dropped = self.ai_totals
        return [
            ("Submissions", str(len(self.rows))),
            ("Tier correct", f"{self.tiers_ok}/{len(self.rows)}"),
            ("Blocking cases caught", f"{caught}/{should}"),
            ("False blocks on clean tools", str(len(self.false_blocks))),
            ("Country-law status correct", f"{regions_ok}/{regions_n}"),
            ("Duplicate match correct", f"{dup_ok}/{dup_n}"),
            ("AI citations verified / dropped", f"{verified} / {dropped}"),
            *self._quality_lines(),
            ("AI reviewer", self.reviewers),
            ("AI review cost", self.ai_cost),
            ("Total time", f"{self.total_ms} ms"),
        ]

    def to_markdown(self) -> str:
        lines = ["# Gate evaluation", "", "## Scorecard", "", "| Measure | Result |", "|---|---|"]
        lines += [f"| {k} | {v} |" for k, v in self.scorecard()]
        if self.run_url:
            lines += ["", f"Langfuse run (open it to compare with other runs): {self.run_url}"]
        lines += ["", "## Per submission", "", "| Submission | Expected | Actual | Caught by | Regions (expected → actual) | AI verified/dropped |", "|---|---|---|---|---|---|"]
        for r in self.rows:
            regions = ", ".join(f"{g.region}: {g.expected or '-'} → {g.actual}" for g in r.regions) or "-"
            mark = "" if r.ok else " ❌"
            lines.append(f"| {r.name}{mark} | {r.expected_tier} | {r.actual_tier} | {', '.join(r.caught_by) or '-'} | {regions} | {r.ai_verified}/{r.ai_dropped} |")
        lines += ["", "## Failure cases (each reproduced by the command shown)", ""]
        if self.failures:
            lines += ["| Submission | Expected | Actual | Why | Reproduce |", "|---|---|---|---|---|"]
            for r in self.failures:
                lines.append(f"| {r.name} | {r.expected_tier} | {r.actual_tier} | {r.known_miss or 'unexplained: investigate'} | `python -m gate check data/submissions/{r.name}` |")
        else:
            lines.append("None.")
        lines += ["", "## Time per layer", "", "| Layer | ms |", "|---|---|"] + [f"| {k} | {v} |" for k, v in self.layer_ms.items()]
        lines += ["", "## Known limitations (not tested here)", ""] + [f"- {item}" for item in KNOWN_LIMITATIONS]
        return "\n".join(lines) + "\n"


def _caught_by(result: CheckResult) -> list[str]:
    blocking = [f for f in result.decision.findings if f.region is None and f.severity >= Severity.HIGH]
    return sorted({f.evidence.layer if f.evidence else f"rule:{f.rule}" for f in blocking})


def _row(name: str, label: Label, result: CheckResult, ms: float, tag_labels: dict | None = None) -> EvalRow:
    d = result.decision
    expected = (tag_labels or {}).get(name)
    return EvalRow(
        name=name,
        expected_tier=label.tier,
        actual_tier=d.tier.label,
        known_miss=label.known_miss,
        caught_by=_caught_by(result),
        regions=[RegionRow(region=r, expected=label.regions.get(r), actual=d.region_status(r)) for r in d.regions],
        similar_expected=label.similar,
        similar_actual=d.similar[0].name if d.similar else None,
        ai_verified=result.ai.verified if result.ai else 0,
        ai_dropped=result.ai.dropped if result.ai else 0,
        ai_layer=result.ai.layer if result.ai else None,
        ai_cached=result.ai.cached if result.ai else False,
        ai_tokens=result.ai.tokens if result.ai else 0,
        ai_cost_usd=result.ai.cost_usd if result.ai else None,
        ai_corrected=result.ai.corrected if result.ai else 0,
        ai_unproven=result.ai.unproven if result.ai else 0,
        ai_tool_calls=result.ai.tools if result.ai else 0,
        tags_found=[(t.tag, t.citation.location.rsplit(":", 1)[0], int(t.citation.location.rsplit(":", 1)[1])) for t in d.tags],
        tags_expected=[(a, b, int(c)) for a, b, c in expected] if expected is not None else None,
        tags_real_model=bool(d.tag_coverage) and "mock" not in d.tag_coverage,
        total_ms=round(ms, 1),
        layer_ms={s.layer: s.duration_ms for s in result.layers},
    )


def _outcome(row: EvalRow) -> dict:
    return {"tier": row.actual_tier, "regions": {g.region: g.actual for g in row.regions}, "caught_by": row.caught_by, "ai_reviewer": row.ai_layer, "ai_verified": row.ai_verified, "ai_dropped": row.ai_dropped}


def _item_input(item) -> dict:
    return item["input"] if isinstance(item, dict) else item.input


def run_eval(data_dir: Path, *, ai_review: bool = True, reviewer: Reviewer | None = None, agent_runner: AgentRunner | None = None, live_dns: bool = False, trace_run: str | None = None, trace_metadata: dict[str, str] | None = None) -> EvalReport:
    """Fresh in-memory database, seed catalogue, then check every submission folder against labels.json.
    With trace_run and Langfuse on, the same checks run as one named dataset run, so runs (a new prompt, a new model) can be compared."""
    service, _, _ = build_service(data_dir, ":memory:", ai_review=ai_review, reviewer=reviewer, agents=False, agent_runner=agent_runner, live_dns=live_dns)
    seeded = [r.ai for r in service.seed(data_dir / "catalogue_seed") if r.ai]
    seed_costs = [a.cost_usd for a in seeded if a.cost_usd is not None]
    labels = load_labels(data_dir / "labels.json")
    tag_labels = {k: v for k, v in json.loads((data_dir / "tag_labels.json").read_text()).items() if not k.startswith("_")} if (data_dir / "tag_labels.json").exists() else {}
    folders = sorted(p for p in (data_dir / "submissions").iterdir() if p.is_dir())
    unlabelled = [p.name for p in folders if p.name not in labels]
    if unlabelled:
        raise ValueError(f"no label for: {', '.join(unlabelled)}")

    rows: dict[str, EvalRow] = {}

    def check_one(folder: Path) -> EvalRow:
        start = time.perf_counter()
        result = service.check(folder)
        rows[folder.name] = _row(folder.name, labels[folder.name], result, (time.perf_counter() - start) * 1000, tag_labels)
        return rows[folder.name]

    run_url = None
    if trace_run and tracing.enabled():

        def task(*, item, **_) -> dict:
            return _outcome(check_one(data_dir / "submissions" / _item_input(item)["submission"]))

        def tier_correct(*, output, expected_output, **_) -> dict:
            return {"name": "tier_correct", "value": output["tier"] == expected_output["tier"], "data_type": "BOOLEAN", "comment": expected_output.get("known_miss") or None}

        def regions_correct(*, output, expected_output, **_) -> list[dict]:
            return [{"name": "regions_correct", "value": output["regions"].get(r) == want, "data_type": "BOOLEAN", "comment": f"{r}: expected {want}"} for r, want in expected_output.get("regions", {}).items()]

        def summary(*, item_results, **_) -> list[dict]:
            report = EvalReport(rows=[rows[n] for n in sorted(rows)])
            caught, should = report.blocking
            return [
                {"name": "tiers_correct", "value": report.tiers_ok / max(len(report.rows), 1), "data_type": "NUMERIC", "comment": f"{report.tiers_ok}/{len(report.rows)}"},
                {"name": "blocking_caught", "value": caught / max(should, 1), "data_type": "NUMERIC", "comment": f"{caught}/{should}"},
                {"name": "false_blocks", "value": len(report.false_blocks), "data_type": "NUMERIC"},
                {"name": "citations_dropped", "value": report.ai_totals[1], "data_type": "NUMERIC"},
            ]

        items = [{"id": f.name, "input": {"submission": f.name}, "expected_output": labels[f.name].model_dump(exclude_none=True), "metadata": {"team": "sample"}} for f in folders]
        run_url = tracing.run_dataset_experiment("tool-gate-labels", items, trace_run, task, [tier_correct, regions_correct], [summary], trace_metadata or {})

    for folder in folders:  # plain run, or any submission the traced run did not reach
        if folder.name not in rows:
            check_one(folder)
    return EvalReport(
        rows=[rows[f.name] for f in folders],
        run_url=run_url,
        seed_reviews=len(seeded),
        seed_tokens=sum(a.tokens for a in seeded),
        seed_cost_usd=round(sum(seed_costs), 6) if seed_costs else None,
        seed_tool_calls=sum(a.tools for a in seeded),
    )
