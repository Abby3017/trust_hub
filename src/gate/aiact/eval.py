"""Grade the AI Act classifier against hand-written cases (data/ai-act-pack/cases.yaml)."""

from dataclasses import dataclass
from pathlib import Path

import yaml

from gate.agents.runner import AgentRunner
from gate.aiact.assess import Assessor
from gate.aiact.models import Fact, UseCase
from gate.aiact.rules import decide


@dataclass
class CaseRow:
    id: str
    note: str
    expected: str
    expected_human: bool
    actual: str
    human: bool
    dropped: int
    source: str
    tokens: int
    cost_usd: float | None
    rules_only: str  # the verdict when the gold facts are fed straight to the rule engine, no model at all

    @property
    def ok(self) -> bool:
        return self.expected == self.actual and self.expected_human == self.human

    @property
    def rules_ok(self) -> bool:
        return self.rules_only == self.expected


def load_cases(data_dir: Path) -> list[dict]:
    return yaml.safe_load((data_dir / "ai-act-pack" / "cases.yaml").read_text())["cases"]


def _gold(case: dict, uc: UseCase) -> list[Fact]:
    fields = uc.fields()
    return [Fact(name=f["name"], value=f["value"], quote=f["quote"], field=next(k for k, v in fields.items() if f["quote"] in v), confidence=f["confidence"]) for f in case["facts"]]


def run_eval(data_dir: Path, runner: AgentRunner) -> list[CaseRow]:
    assessor = Assessor(data_dir, runner)
    rows = []
    for case in load_cases(data_dir):
        uc = UseCase(id=case["id"], **case["use_case"])
        record = assessor.assess(uc)
        gold = decide(_gold(case, uc), case["missing"], uc.profiles_people, False, assessor.pack)
        rows.append(CaseRow(case["id"], case.get("note", ""), case["expect"]["result"], case["expect"]["human"], record.verdict.result, record.verdict.requires_human, record.dropped_facts, record.source, record.tokens, record.cost_usd, gold.result))
    return rows


def to_markdown(rows: list[CaseRow], pack_version: str) -> str:
    ok = sum(r.ok for r in rows)
    spent = [r.cost_usd for r in rows if r.cost_usd]
    lines = [
        "# AI Act classifier evaluation", "",
        f"Law pack version {pack_version}. {len(rows)} hand-labelled cases. Answers came from: {', '.join(sorted({r.source for r in rows}))}.", "",
        "| Measure | Result |", "|---|---|",
        f"| Result and human gate both correct | {ok}/{len(rows)} |",
        f"| Result correct | {sum(r.expected == r.actual for r in rows)}/{len(rows)} |",
        f"| Human gate correct | {sum(r.expected_human == r.human for r in rows)}/{len(rows)} |",
        f"| Rule engine alone, gold facts, no model | {sum(r.rules_ok for r in rows)}/{len(rows)} |",
        f"| Facts dropped (quote not in the use case) | {sum(r.dropped for r in rows)} |",
        f"| Cases that go to a person | {sum(r.human for r in rows)}/{len(rows)} |",
        f"| Tokens | {sum(r.tokens for r in rows)}" + (f"; cost ${sum(spent):.4f} for the live calls" if spent else "") + " |", "",
        "| Case | Expected | Actual | Person needed (expected → actual) | Dropped | Rules only | Note |", "|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        mark = "" if r.ok else " ❌"
        lines.append(f"| {r.id}{mark} | {r.expected} | {r.actual} | {'yes' if r.expected_human else 'no'} → {'yes' if r.human else 'no'} | {r.dropped} | {r.rules_only} | {r.note} |")
    return "\n".join(lines) + "\n"
