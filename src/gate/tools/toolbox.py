"""Read-only tools the AI reviewer may call, so it measures the tool instead of guessing what its code does.

Every tool works on the submitted files and the gate's own rule data only. None runs code, opens the network or writes anything,
and each result carries file:line so a person can check it. A finding that leans on a tool names the call, and the gate re-runs that call to prove it."""
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from gate import tracing
from gate.models import Facts, Submission
from gate.policy import Policy, load_policy
from gate.regions import RegionPack, load_packs
from gate.team_policy import PolicyPack, load_policies

MAX_CALLS = 8  # per review: a model that keeps calling tools is cut off
MAX_ITEMS = 40  # per list in one result


class ToolCall(BaseModel):
    name: str
    args: dict
    ok: bool = True
    output: dict  # always has a one-line "summary"; on failure, an "error"


class LookupRuleArgs(BaseModel):
    id: str = Field(description="A rule id such as EU-01, UK-04, CO-02 or PC-01")


class TablesArgs(BaseModel):
    file: str | None = Field(default=None, description="One file of the tool; leave empty to read every file")


class NoArgs(BaseModel):
    pass


_NAME = r"""[`"\[]?([A-Za-z_][\w$]*(?:\.[A-Za-z_][\w$]*)*)[`"\]]?"""
_WRITES = [re.compile(p, re.I) for p in (rf"\bINSERT\s+INTO\s+{_NAME}", rf"\bUPDATE\s+{_NAME}\s+SET\b", rf"\bDELETE\s+FROM\s+{_NAME}", rf"\bMERGE\s+INTO\s+{_NAME}")]
_READ = re.compile(rf"\b(?:FROM|JOIN)\s+{_NAME}", re.I)
_NOT_TABLES = {"select", "values", "lateral", "unnest", "dual"}


def _strict(schema: dict) -> dict:
    """OpenAI only parses `strict` tools: every property listed as required (an optional one becomes nullable), no extras, no defaults or titles."""
    out = {k: v for k, v in schema.items() if k not in ("title", "default")}
    props = {name: {k: v for k, v in prop.items() if k not in ("title", "default")} for name, prop in schema.get("properties", {}).items()}
    return {**out, "properties": props, "required": list(props), "additionalProperties": False}


def _line(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def _cut(items: list, key: str, out: dict) -> list:
    if len(items) > MAX_ITEMS:
        out[f"{key}_truncated"] = len(items) - MAX_ITEMS
    return items[:MAX_ITEMS]


class ToolBox:
    """The tools, for one submission. `run` is what the model calls (counted and capped); `replay` re-runs a call to prove it."""

    def __init__(self, sub: Submission, facts: Facts, policy: Policy, packs: dict[str, RegionPack], policies: dict[str, PolicyPack], max_calls: int = MAX_CALLS) -> None:
        self._sub, self._facts, self._policy, self._packs, self._policies = sub, facts, policy, packs, policies
        self.max_calls = max_calls
        self.calls: list[ToolCall] = []
        self._tools: dict[str, tuple[type[BaseModel], Callable[[Any], dict], str]] = {
            "declared_vs_used": (NoArgs, self._declared_vs_used, "Compare what the manifest declares (connectors, outside hosts, writes) with what the code really uses. Use it before claiming the tool does something it did not declare."),
            "tables_touched": (TablesArgs, self._tables_touched, "List the database tables the tool's SQL text reads and writes, with file:line. Finds only SQL written out as text, not queries built from variables."),
            "lookup_rule": (LookupRuleArgs, self._lookup_rule, "Fetch the exact text of one law rule (EU-01, UK-04, ...) or company/team policy rule (CO-02, PC-01, ...), with its source and sign-off status."),
        }

    def specs(self) -> list[dict]:
        return [{"type": "function", "function": {"name": name, "description": text, "strict": True, "parameters": _strict(model.model_json_schema())}} for name, (model, _, text) in self._tools.items()]

    def run(self, name: str, raw: str | dict) -> ToolCall:
        name = name.rsplit(".", 1)[-1]
        if len(self.calls) >= self.max_calls:
            call = ToolCall(name=name, args={}, ok=False, output={"error": f"tool limit reached ({self.max_calls} calls); answer with what you have", "summary": "tool limit reached"})
        else:
            with tracing.span(f"tool:{name}") as step:
                call = self.replay(name, raw)
                step.update(input=call.args, output=call.output)
        self.calls.append(call)
        return call

    def replay(self, name: str, raw: str | dict) -> ToolCall:
        """Run one call without counting it. The tools are pure, so the same call must give the same answer."""
        name = name.rsplit(".", 1)[-1]  # a model may cite "functions.declared_vs_used"; the tool is the last part
        entry = self._tools.get(name)
        if entry is None:
            return ToolCall(name=name, args={}, ok=False, output={"error": f"unknown tool {name}; the tools are {sorted(self._tools)}", "summary": "unknown tool"})
        model, fn, _ = entry
        try:
            args = model.model_validate(json.loads(raw) if isinstance(raw, str) and raw.strip() else raw or {})
            return ToolCall(name=name, args=args.model_dump(), output=fn(args))
        except (ValidationError, ValueError) as exc:  # bad JSON, bad arguments, or a file that is not in the tool
            return ToolCall(name=name, args=raw if isinstance(raw, dict) else {}, ok=False, output={"error": str(exc).splitlines()[0][:200], "summary": "call failed"})

    def _declared_vs_used(self, _: NoArgs) -> dict:
        m, f = self._sub.manifest, self._facts
        used: dict[str, str] = {}
        for r in f.connectors_used:
            used.setdefault(r.value, r.location)
        out: dict = {
            "used_not_declared": [{"connector": c, "location": loc} for c, loc in used.items() if c not in m.connectors],
            "declared_not_used": [c for c in m.connectors if c not in used],
            "egress_not_declared": [{"host": r.value, "location": r.location} for r in f.egress if r.value not in m.egress],
            "writes_not_declared": [{"write": r.value, "location": r.location} for r in f.writes if r.value not in m.writes],
            "declared": {"connectors": m.connectors, "egress": m.egress, "writes": m.writes},
        }
        said = [f"uses {x['connector']} ({x['location']}) but the manifest does not declare it" for x in out["used_not_declared"]]
        said += [f"calls {x['host']} ({x['location']}), not declared" for x in out["egress_not_declared"]]
        said += [f"writes via {x['write']} ({x['location']}), not declared" for x in out["writes_not_declared"]]
        said += [f"declares {c} but never uses it" for c in out["declared_not_used"]]
        out["summary"] = "; ".join(said) if said else "everything the code uses is declared"
        return out

    def _tables_touched(self, args: TablesArgs) -> dict:
        if args.file is not None and args.file not in self._sub.files:
            raise ValueError(f"no such file {args.file}; the files are {sorted(self._sub.files)}")
        reads: list[dict] = []
        writes: list[dict] = []
        for path in [args.file] if args.file else sorted(self._sub.files):
            text = self._sub.files[path]
            for pattern in _WRITES:
                for m in pattern.finditer(text):
                    writes.append({"table": m.group(1), "location": f"{path}:{_line(text, m.start())}"})
            for m in _READ.finditer(text):
                before = text[max(0, m.start() - 400) : m.start()].rsplit(";", 1)[-1]  # this statement only
                on_line = text[text.rfind("\n", 0, m.start()) + 1 : m.start()]
                if m.group(1).lower() in _NOT_TABLES or re.search(r"DELETE\s*$", before, re.I) or not re.search(r"\bSELECT\b", before, re.I) or re.match(r"\s*(#|//|--|\*|/\*)", on_line):
                    continue  # DELETE FROM is a write; a FROM with no SELECT before it, or inside a comment, is prose, not SQL
                reads.append({"table": m.group(1), "location": f"{path}:{_line(text, m.start())}"})
        out: dict = {"note": "Reads SQL written out as text only: a query built from variables is not seen."}
        out["reads"], out["writes"] = _cut(reads, "reads", out), _cut(writes, "writes", out)
        names = lambda rows: ", ".join(sorted({r["table"] for r in rows})) or "none"  # noqa: E731
        out["summary"] = f"reads {names(reads)}; writes {names(writes)}"
        return out

    def _lookup_rule(self, args: LookupRuleArgs) -> dict:
        wanted = args.id.strip().lower()
        for pack in self._packs.values():
            for c in pack.checks:
                if c.id.lower() == wanted:
                    return {"found": True, "kind": "law", "id": c.id, "pack": pack.name, "region": pack.region, "status": pack.status, "title": c.title, "reference": c.ref, "requirement": c.requirement, "url": c.url, "summary": f"{c.id} ({c.ref}, {pack.name}, {pack.status}): {c.requirement}"}
        for pack in self._policies.values():
            for c in pack.checks:
                if c.id.lower() == wanted:
                    return {"found": True, "kind": "policy", "id": c.id, "pack": pack.name, "scope": pack.scope, "owner": pack.owner, "status": pack.status, "title": c.title, "source": c.source, "requirement": c.requirement, "summary": f"{c.id} ({c.source}, {pack.name}, {pack.status}): {c.requirement}"}
        known = sorted([c.id for p in self._packs.values() for c in p.checks] + [c.id for p in self._policies.values() for c in p.checks])
        return {"found": False, "known_ids": known, "summary": f"no rule {args.id}"}


def toolbox_factory(data_dir: Path) -> Callable[[Submission, Facts], ToolBox]:
    """A fresh toolbox per review, built on the same rule data the gate itself uses."""
    policy, packs, policies = load_policy(data_dir), load_packs(data_dir), load_policies(data_dir)
    return lambda sub, facts: ToolBox(sub, facts, policy, packs, policies)
