"""What the gate is worth, in hours and CHF.

Every figure comes from two places: what builders declared (hours a week, users, hourly rate: a *claim*) and the assumptions in
data/value_assumptions.json (review times and rates: *placeholders* to replace with measured ones). Nothing here is a check,
and nothing here changes a decision.
"""

import csv
import io
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel, Field

from gate.models import Severity
from gate.store import StoredSubmission

SECRET_RULE = "secret"


class ReviewStep(BaseModel):
    minutes: float
    who: str  # a key of rates_chf_per_hour


class GateMinutes(BaseModel):
    base: float
    per_finding_to_read: float
    who: str


class Assumptions(BaseModel):
    note: str = Field(default="", alias="_note")
    rates_chf_per_hour: dict[str, float]
    manual_review_minutes: dict[str, ReviewStep]
    with_gate_minutes: GateMinutes
    findings_to_read_from: str = "Medium"
    duplicate_build_hours: float = 16
    usd_to_chf: float = 0.8
    weeks_per_year: int = 52

    def rate(self, who: str) -> float:
        return self.rates_chf_per_hour[who]

    @property
    def manual_minutes(self) -> float:
        return sum(s.minutes for s in self.manual_review_minutes.values())


def load_assumptions(data_dir: Path) -> Assumptions:
    return Assumptions.model_validate_json((data_dir / "value_assumptions.json").read_text())


class Usage(BaseModel):
    """How much a live tool is used. Sample data until the platform keeps a real run log."""

    runs_30d: int = 0
    live_weeks: float | None = None  # when known (sample data), overrides the weeks since approval


class ToolValue(BaseModel):
    id: str
    name: str
    team: str
    owner: str
    status: str
    claimed: bool  # the builder declared hours saved
    hours_per_week_per_user: float = 0
    users: int = 0
    rate_chf: float = 0
    yearly_chf: float = 0  # run-rate if it keeps running: hours x users x weeks x rate
    weeks_live: float = 0
    hours_to_date: float = 0
    builder_chf_to_date: float = 0
    runs_30d: int = 0
    review_minutes_saved: float = 0
    review_saved_chf: float = 0
    duplicate_flagged: bool = False
    duplicate_chf: float = 0
    ai_cost_chf: float = 0
    net_chf: float = 0
    likes: int = 0  # colleagues who said it helped; counted, not priced


class Totals(BaseModel):
    tools_checked: int = 0
    tools_live: int = 0
    claims: int = 0
    hours_saved_to_date: float = 0  # builders' users
    builder_chf_to_date: float = 0
    yearly_run_rate_chf: float = 0
    review_hours_saved: float = 0  # managers, security, legal
    review_chf_saved: float = 0
    duplicates_flagged: int = 0
    duplicate_chf: float = 0
    ai_cost_chf: float = 0
    net_chf: float = 0
    likes: int = 0
    blocked: int = 0  # shown as counts: no price is put on an incident avoided
    secrets_caught: int = 0


class ValueReport(BaseModel):
    tools: list[ToolValue]
    total: Totals
    by_team: dict[str, Totals]
    assumptions: Assumptions


def review_saving(item: StoredSubmission, a: Assumptions) -> tuple[float, float]:
    """(minutes, CHF) a submission's checks saved: the manual review it replaced, minus the time a person still spends on its findings."""
    floor = Severity[a.findings_to_read_from.upper()]
    to_read = sum(f.severity >= floor for f in item.decision.findings)
    gate = a.with_gate_minutes.base + a.with_gate_minutes.per_finding_to_read * to_read
    manual_chf = sum(s.minutes / 60 * a.rate(s.who) for s in a.manual_review_minutes.values())
    gate_chf = gate / 60 * a.rate(a.with_gate_minutes.who)
    return max(a.manual_minutes - gate, 0), max(manual_chf - gate_chf, 0)


def _weeks_since(iso: str | None, today: datetime) -> float:
    if not iso:
        return 0
    return max((today - datetime.fromisoformat(iso)).total_seconds() / (7 * 86400), 0)


def _tool(item: StoredSubmission, a: Assumptions, usage: Usage, approved_at: str | None, ai_cost_usd: float, today: datetime, likes: int = 0) -> ToolValue:
    m, v = item.manifest, item.manifest.value
    live = item.status == "approved"
    minutes, review_chf = review_saving(item, a)
    reuse = item.status != "approved" and any(c.verdict == "same-job" and c.recommendation == "reuse" for c in item.decision.compare)
    rate = v.hourly_rate_chf if v else a.rate("builder")
    duplicate_chf = a.duplicate_build_hours * rate if reuse else 0
    t = ToolValue(id=item.id, name=m.name, team=m.team, owner=m.owner, status=item.status, claimed=v is not None, runs_30d=usage.runs_30d, review_minutes_saved=minutes, review_saved_chf=review_chf, duplicate_flagged=reuse, duplicate_chf=duplicate_chf, ai_cost_chf=ai_cost_usd * a.usd_to_chf, likes=likes)
    if v:
        weekly = v.hours_saved_per_week * v.users
        t.hours_per_week_per_user, t.users, t.rate_chf = v.hours_saved_per_week, v.users, v.hourly_rate_chf
        t.yearly_chf = weekly * a.weeks_per_year * v.hourly_rate_chf
        if live:  # only a tool that is approved and running saves its users anything
            t.weeks_live = usage.live_weeks if usage.live_weeks is not None else _weeks_since(approved_at, today)
            t.hours_to_date = weekly * t.weeks_live
            t.builder_chf_to_date = t.hours_to_date * v.hourly_rate_chf
    t.net_chf = t.builder_chf_to_date + t.review_saved_chf + t.duplicate_chf - t.ai_cost_chf
    return t


def _sum(tools: list[ToolValue], items: dict[str, StoredSubmission]) -> Totals:
    t = Totals(tools_checked=len(tools))
    for x in tools:
        item = items[x.id]
        t.tools_live += x.status == "approved"
        t.claims += x.claimed
        t.hours_saved_to_date += x.hours_to_date
        t.builder_chf_to_date += x.builder_chf_to_date
        t.yearly_run_rate_chf += x.yearly_chf if x.status == "approved" else 0
        t.review_hours_saved += x.review_minutes_saved / 60
        t.review_chf_saved += x.review_saved_chf
        t.duplicates_flagged += x.duplicate_flagged
        t.duplicate_chf += x.duplicate_chf
        t.ai_cost_chf += x.ai_cost_chf
        t.net_chf += x.net_chf
        t.likes += x.likes
        t.blocked += item.decision.block_reason is not None
        t.secrets_caught += any(f.rule == SECRET_RULE for f in item.decision.findings)
    return t


def build_report(items: list[StoredSubmission], a: Assumptions, usage: dict[str, Usage] | None = None, approved_at: dict[str, str] | None = None, ai_cost_usd: dict[str, float] | None = None, today: datetime | None = None, likes: dict[str, int] | None = None) -> ValueReport:
    """Pure: everything it needs is passed in, so the same inputs always give the same numbers."""
    today = today or datetime.now(timezone.utc)
    usage, approved_at, ai_cost_usd, likes = usage or {}, approved_at or {}, ai_cost_usd or {}, likes or {}
    tools = [_tool(i, a, usage.get(i.manifest.name, Usage()), approved_at.get(i.id), ai_cost_usd.get(i.id, 0.0), today, likes.get(i.id, 0)) for i in items]
    by_id = {i.id: i for i in items}
    teams = sorted({t.team for t in tools})
    return ValueReport(tools=tools, total=_sum(tools, by_id), by_team={team: _sum([t for t in tools if t.team == team], by_id) for team in teams}, assumptions=a)


class Projection(BaseModel):
    tools_per_month: int
    tools_in_a_year: int
    approval_rate: float
    average_yearly_chf_per_live_tool: float
    average_review_chf_per_tool: float
    run_rate_chf: float


def project(report: ValueReport, tools_per_month: int) -> Projection:
    """Yearly run-rate if this many tools are submitted every month and the same share get approved. A what-if, not a forecast."""
    done = [t for t in report.tools if t.status != "pending"]
    live = [t for t in report.tools if t.status == "approved" and t.claimed]
    approval = sum(t.status == "approved" for t in done) / len(done) if done else 0
    yearly = sum(t.yearly_chf for t in live) / len(live) if live else 0
    review = sum(t.review_saved_chf for t in report.tools) / len(report.tools) if report.tools else 0
    n = tools_per_month * 12
    return Projection(tools_per_month=tools_per_month, tools_in_a_year=n, approval_rate=approval, average_yearly_chf_per_live_tool=yearly, average_review_chf_per_tool=review, run_rate_chf=n * (approval * yearly + review))


CSV_COLUMNS = ["name", "team", "owner", "status", "claimed", "hours_per_week_per_user", "users", "rate_chf", "yearly_chf", "weeks_live", "hours_to_date", "builder_chf_to_date", "runs_30d", "review_minutes_saved", "review_saved_chf", "duplicate_flagged", "duplicate_chf", "ai_cost_chf", "net_chf", "likes"]


def tools_csv(report: ValueReport) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=CSV_COLUMNS, extrasaction="ignore")
    writer.writeheader()
    for t in sorted(report.tools, key=lambda x: -x.net_chf):
        writer.writerow({k: round(v, 2) if isinstance(v, float) else "'" + v if isinstance(v, str) and v.startswith(("=", "+", "-", "@", "\t", "\r")) else v for k, v in t.model_dump().items()})
    return out.getvalue()
