import json
import time
from collections import defaultdict
from pathlib import Path

from pydantic import BaseModel, Field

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


class EvalReport(BaseModel):
    rows: list[EvalRow]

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
            ("AI reviewer", self.reviewers),
            ("AI review cost", self.ai_cost),
            ("Total time", f"{self.total_ms} ms"),
        ]

    def to_markdown(self) -> str:
        lines = ["# Gate evaluation", "", "## Scorecard", "", "| Measure | Result |", "|---|---|"]
        lines += [f"| {k} | {v} |" for k, v in self.scorecard()]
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


def _row(name: str, label: Label, result: CheckResult, ms: float) -> EvalRow:
    d = result.decision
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
        total_ms=round(ms, 1),
        layer_ms={s.layer: s.duration_ms for s in result.layers},
    )


def run_eval(data_dir: Path, *, ai_review: bool = True, reviewer: Reviewer | None = None) -> EvalReport:
    """Fresh in-memory database, seed catalogue, then check every submission folder against labels.json."""
    service, _, _ = build_service(data_dir, ":memory:", ai_review=ai_review, reviewer=reviewer)
    service.seed(data_dir / "catalogue_seed")
    labels = load_labels(data_dir / "labels.json")
    folders = sorted(p for p in (data_dir / "submissions").iterdir() if p.is_dir())
    unlabelled = [p.name for p in folders if p.name not in labels]
    if unlabelled:
        raise ValueError(f"no label for: {', '.join(unlabelled)}")
    rows = []
    for folder in folders:
        start = time.perf_counter()
        result = service.check(folder)
        rows.append(_row(folder.name, labels[folder.name], result, (time.perf_counter() - start) * 1000))
    return EvalReport(rows=rows)
