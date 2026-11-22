from typing import Any, Literal

from pydantic import BaseModel, Field


class GuardResult(BaseModel):
    """One deterministic check on an AI call. The auditor runs these before it asks a model anything."""

    name: str
    ok: bool
    detail: str = ""
    hard: bool = True  # a failed hard guard means out of scope; a failed soft guard is a warning


class AuditVerdict(BaseModel):
    """The auditor's view of one AI call: did it stay in its lane?"""

    status: Literal["in-scope", "warning", "out-of-scope"]
    guards: list[GuardResult] = Field(default_factory=list)
    issues: list[str] = Field(default_factory=list)
    summary: str = ""
    judge: str = ""  # who judged: mock-judge (code guards only) or openai:<model>


class AgentCall(BaseModel):
    """One AI call, with exactly what it was given and what it returned. Readable without Langfuse."""

    id: int | None = None
    submission_id: str
    agent: str  # review, compare, fix or audit
    model: str = ""
    prompt_version: str = ""
    source: Literal["live", "cache", "mock"]
    input: Any = None
    output: Any = None
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = None
    trace_id: str | None = None
    observation_id: str | None = None
    audit: AuditVerdict | None = None


class FixStep(BaseModel):
    """One piece of advice: which findings it covers, what is wrong, how to fix it, how to check."""

    finding_ids: list[str]
    problem: str
    how_to_fix: str
    example: str = ""
    how_to_verify: str = ""
    from_hint: bool = False  # the standard guidance for the rule: used offline, or to cover a finding the AI skipped


class FixAdvice(BaseModel):
    """What to change to get a tool through the gate. Guidance for the person; it never edits the tool."""

    summary: str
    steps: list[FixStep]
    source: Literal["live", "cache", "mock"]
    model: str = ""
