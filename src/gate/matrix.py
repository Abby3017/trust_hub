"""Compare several reviewer setups (model x prompt version / tools on or off) on the same labelled set, in one table.

The question it answers: when the model, the prompt or the tools change, what moves? Accuracy, but also tokens, time, tool calls
and how many findings the verifier throws away. Remove one piece at a time and keep it only if the lighter setup scores clearly worse.

Safe by default: a variant is replayed from the committed cache and never calls a model unless `live=True`.
A variant with answers missing from the cache would silently fall back to the mock reviewer, so it is reported as incomplete, never as a score."""

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from gate.ai_review import Reviewer
from gate.eval import EvalReport, run_eval
from gate.llm_review import DEFAULT_MODEL, PROMPT_VERSION, TOOLS_PROMPT_VERSION, make_reviewer


@dataclass(frozen=True)
class Variant:
    model: str
    tools: bool  # the review may call the read-only tools; this also selects prompt version review-v3

    @property
    def prompt_version(self) -> str:
        return TOOLS_PROMPT_VERSION if self.tools else PROMPT_VERSION

    @property
    def label(self) -> str:
        return f"{self.model} · {self.prompt_version} · tools {'on' if self.tools else 'off'}"


class MatrixRow(BaseModel):
    label: str
    model: str
    prompt_version: str
    tools: bool
    status: Literal["complete", "incomplete"]
    note: str = ""
    submissions: int
    tiers_ok: int
    blocking_caught: int
    blocking_total: int
    false_blocks: int
    regions_ok: int
    regions_total: int
    proposed: int  # findings the real model proposed (verified + dropped + unproven)
    dropped: int
    unproven: int
    corrected: int
    tool_calls: int
    tokens: int
    cost_usd: float | None  # only what this run paid for; replays from the cache cost nothing
    total_ms: float


def variants(models: list[str], tools: Literal["off", "on", "both"] = "both") -> list[Variant]:
    flags = {"off": [False], "on": [True], "both": [False, True]}[tools]
    return [Variant(model=m, tools=t) for m in models for t in flags]


def _row(v: Variant, report: EvalReport) -> MatrixRow:
    q = report.ai_quality
    caught, should = report.blocking
    regions_ok, regions_n = report.region_checks
    fallback = sum(1 for r in report.rows if not r.ai_is_model)
    costs = [r.ai_cost_usd for r in report.rows if r.ai_cost_usd is not None] + ([report.seed_cost_usd] if report.seed_cost_usd is not None else [])
    return MatrixRow(
        label=v.label,
        model=v.model,
        prompt_version=v.prompt_version,
        tools=v.tools,
        status="incomplete" if fallback else "complete",
        note=f"{fallback} of {len(report.rows)} answers are not in the cache, so the mock reviewer stood in; run with --live (costs money) to fill them" if fallback else "",
        submissions=len(report.rows),
        tiers_ok=report.tiers_ok,
        blocking_caught=caught,
        blocking_total=should,
        false_blocks=len(report.false_blocks),
        regions_ok=regions_ok,
        regions_total=regions_n,
        proposed=q.proposed if q else 0,
        dropped=q.dropped if q else 0,
        unproven=q.unproven if q else 0,
        corrected=q.corrected if q else 0,
        tool_calls=(q.tool_calls if q else 0) + report.seed_tool_calls,
        tokens=sum(r.ai_tokens for r in report.rows) + report.seed_tokens,
        cost_usd=round(sum(costs), 6) if costs else None,
        total_ms=report.total_ms,
    )


def run_matrix(
    data_dir: Path,
    setups: list[Variant],
    *,
    live: bool = False,
    env: Mapping[str, str] = os.environ,
    cache_dir: Path | None = None,
    reviewer_for: Callable[[Variant], Reviewer] | None = None,
) -> list[MatrixRow]:
    """One full evaluation per setup. `reviewer_for` lets a test plug in a fake reviewer."""

    def default_reviewer(v: Variant) -> Reviewer:
        return make_reviewer(data_dir, offline=not live, env={**env, "GATE_REVIEW_MODEL": v.model, "GATE_AI_TOOLS": "1" if v.tools else "0"}, cache_dir=cache_dir)

    make = reviewer_for or default_reviewer
    return [_row(v, run_eval(data_dir, reviewer=make(v))) for v in setups]


def default_models(env: Mapping[str, str] = os.environ) -> list[str]:
    return [env.get("GATE_REVIEW_MODEL") or DEFAULT_MODEL]


def to_markdown(rows: list[MatrixRow]) -> str:
    head = ["Setup", "Status", "Tiers", "Blocking caught", "False blocks", "Law status", "AI proposed", "Dropped", "Line fixed", "Tool calls", "Tokens", "Cost (this run)", "Time ms"]
    lines = ["# Reviewer matrix", "", "Same labelled set, one setup per row. Remove one piece at a time; keep it only if the lighter row scores clearly worse.", "", "| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in rows:
        if r.status == "incomplete":  # a mixed mock-and-model result would look like a score; do not show one
            lines.append(f"| {r.label} | ⚠ incomplete | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a | n/a |")
            continue
        drop = f"{r.dropped} ({r.dropped / r.proposed:.0%})" if r.proposed else "0"
        cost = "$0 (replay)" if not r.cost_usd else f"${r.cost_usd:.4f}"
        lines.append(
            f"| {r.label} | complete | {r.tiers_ok}/{r.submissions} | {r.blocking_caught}/{r.blocking_total} | {r.false_blocks} | {r.regions_ok}/{r.regions_total} | {r.proposed} | {drop} | {r.corrected} | {r.tool_calls} | {r.tokens:,} | {cost} | {r.total_ms} |"
        )
    notes = [f"- **{r.label}**: {r.note}" for r in rows if r.note]
    if notes:
        lines += ["", "## Not comparable yet", ""] + notes
    lines += ["", "Accuracy columns grade the labelled submissions only. Tokens, tool calls and cost include the catalogue tools the evaluation also reviews to seed the catalogue. Tokens are those recorded when the answer was produced. Cost counts only live calls made by this run. Dropped = findings whose quote is not in the tool (rate = dropped / proposed). A few tools are too small a sample to call a rate."]
    return "\n".join(lines) + "\n"
