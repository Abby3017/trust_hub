from enum import IntEnum
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator, model_validator

from gate.aiact.models import Assessment


class Tier(IntEnum):
    TIER_0 = 0
    TIER_1 = 1
    TIER_2 = 2
    BLOCKED = 3

    @property
    def label(self) -> str:
        return "Blocked" if self is Tier.BLOCKED else f"Tier {self.value}"


class Severity(IntEnum):
    """Findings at or above BLOCKS_AT stop a tool; the rest are for the reviewer to weigh."""

    INFO = 0
    LOW = 1
    MEDIUM = 2
    HIGH = 3
    BLOCKER = 4

    @property
    def label(self) -> str:
        return self.name.capitalize()


BLOCKS_AT = Severity.HIGH


def parse_severity(value: object) -> object:
    if isinstance(value, str):
        try:
            return Severity[value.upper()]
        except KeyError:
            raise ValueError(f"unknown severity '{value}'; use one of {[s.name.lower() for s in Severity]}") from None
    return value


SeverityLevel = Annotated[Severity, BeforeValidator(parse_severity)]  # accepts "high" as well as the enum


Lower = Annotated[str, BeforeValidator(lambda v: v.strip().lower() if isinstance(v, str) else v)]  # rule packs use lower case


class Llm(BaseModel):
    used: bool = False
    endpoint_region: Lower | None = None  # where the model runs, e.g. "eu", "us"


class Privacy(BaseModel):
    """What the builder declares about personal data; the region rule packs check it."""

    data_location: Lower | None = None  # where data is processed or stored
    categories: list[Lower] = Field(default_factory=list)  # e.g. name, health
    lawful_basis: str | None = None
    transfer_mechanism: Lower | None = None  # scc, bcr, idta, uk_addendum, adequacy
    automated_decision: bool = False  # decides things about people
    human_review: bool = False  # a person reviews before it takes effect
    dpia_ref: str | None = None
    retention_days: int | None = None


class Value(BaseModel):
    """What the builder says the tool saves. A claim: shown as "claimed" and never used by any check."""

    model_config = ConfigDict(extra="forbid")

    hours_saved_per_week: float = Field(ge=0, le=40)  # per person using it
    users: int = Field(ge=1, le=100_000)  # how many people use it
    hourly_rate_chf: float = Field(default=60, ge=50)  # their hourly cost, not a salary


class AiSystem(BaseModel):
    """What the EU AI Act check needs and the rest of the manifest does not say. All optional: what is missing sends the case to a person."""

    model_config = ConfigDict(extra="forbid")

    description: str = ""
    users: str = ""
    affected_people: str = ""
    decision_type: str = ""
    profiles_people: bool | None = None


class Manifest(BaseModel):
    """What the builder claims about the tool (tool.yaml)."""

    model_config = ConfigDict(extra="forbid")

    name: str
    version: str = "1.0"
    type: Literal["skill", "workflow", "code"]
    language: Literal["python", "typescript"] | None = None
    entrypoint: str | None = None
    owner: str
    team: str
    purpose: str
    data_class: Literal["public", "internal", "confidential", "restricted"]
    personal_data: bool = False
    connectors: list[str] = Field(default_factory=list)
    writes: list[str] = Field(default_factory=list)
    egress: list[str] = Field(default_factory=list)
    llm: Llm = Field(default_factory=Llm)
    regions: list[str]  # required: where it will be used, e.g. eu, uk, us. The country-law packs run per region.
    privacy: Privacy = Field(default_factory=Privacy)
    value: Value | None = None  # the time the tool saves; for the value dashboard only
    ai_system: AiSystem | None = None  # read only by the EU AI Act check

    @field_validator("regions")
    @classmethod
    def _at_least_one_region(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("declare at least one region where the tool will be used, for example regions: [uk]")
        return [r.strip().lower() for r in value]  # rule packs and findings use lower case

    @model_validator(mode="after")
    def _code_needs_language_and_entrypoint(self) -> "Manifest":
        if self.type == "code" and not (self.language and self.entrypoint):
            raise ValueError("code tools need 'language' and 'entrypoint'")
        return self

    @property
    def artifact_file(self) -> str:
        """The file inside the submission folder that holds the tool itself."""
        if self.type == "workflow":
            return "workflow.json"
        if self.type == "skill":
            return "SKILL.md"
        assert self.entrypoint
        return self.entrypoint


class Submission(BaseModel):
    manifest: Manifest
    files: dict[str, str]  # relative path -> text, tool.yaml excluded

    @property
    def artifact(self) -> str:
        return self.files[self.manifest.artifact_file]


class Ref(BaseModel):
    """One piece of evidence: what was found, where, and which layer found it."""

    model_config = ConfigDict(frozen=True)

    value: str
    location: str
    layer: str


class Facts(BaseModel):
    """What the analyzers observed. Rules compare this with the manifest."""

    connectors_used: list[Ref] = Field(default_factory=list)
    writes: list[Ref] = Field(default_factory=list)
    unapproved_writes: list[Ref] = Field(default_factory=list)
    egress: list[Ref] = Field(default_factory=list)
    secrets: list[Ref] = Field(default_factory=list)
    risky_calls: list[Ref] = Field(default_factory=list)
    unreviewed_steps: list[Ref] = Field(default_factory=list)  # workflow steps the scanner cannot read

    @classmethod
    def merge(cls, parts: list["Facts"]) -> "Facts":
        merged = cls()
        for part in parts:
            for name in cls.model_fields:
                getattr(merged, name).extend(getattr(part, name))
        return merged


class LayerStat(BaseModel):
    layer: str
    duration_ms: float
    findings: int


class Citation(BaseModel):
    location: str  # file:line, as found in the tool
    quote: str  # exact text found at that line
    reported_location: str | None = None  # what the model said, when the line had to be corrected


class ToolRef(BaseModel):
    """A tool call a finding leans on. The gate re-runs it to prove the finding."""

    tool: str
    args: str = "{}"  # the arguments as JSON, as the model sent them


class AiFinding(BaseModel):
    """One difference between what the builder claims and what the tool does."""

    kind: Literal["purpose_mismatch", "undeclared_data_flow", "hardcoded_credential", "instruction_risk", "automated_decision", "personal_data"]
    severity: SeverityLevel
    claim: str
    actual: str
    citation: Citation
    evidence: list[ToolRef] = Field(default_factory=list)  # tool calls that show it; empty when the quote alone carries the finding


class Law(BaseModel):
    """Which provision of which law a finding rests on, and where that rule came from."""

    pack: str
    pack_version: str
    pack_status: str  # draft until Legal signs the pack off
    ref: str  # e.g. "GDPR Art. 44-46"
    provision: str  # what that provision is about
    requirement: str  # what it requires, in plain words
    url: str


class PolicyRef(BaseModel):
    """Which company or team policy a finding rests on, and who owns it."""

    pack: str
    scope: str  # company, or a team name
    owner: str
    version: str
    status: str  # draft until the owner signs it off
    source: str  # the policy document and section
    requirement: str


CheckName = Literal["security", "ai", "law", "policy", "aiact"]
CHECK_TITLES: list[tuple[CheckName, str]] = [("security", "Security rules"), ("ai", "AI review"), ("law", "Country law"), ("policy", "Company and team policy"), ("aiact", "EU AI Act")]


class Finding(BaseModel):
    """An issue the reviewer can rank. Severity starts at the rule's default and can be changed."""

    id: str = ""  # F1, F2, ... within one submission
    check: CheckName = "security"  # which of the four checks raised it
    rule: str
    severity: SeverityLevel
    default_severity: SeverityLevel | None = None
    message: str
    evidence: Ref | None = None
    region: str | None = None  # set for country-law findings
    law: Law | None = None
    policy: PolicyRef | None = None
    triggered_by: str | None = None  # set when an AI-verified fact, not the declaration, caused this finding
    proven_by: list[str] = Field(default_factory=list)  # the tools whose results back an AI finding (each call was re-run and reproduced)

    @model_validator(mode="after")
    def _remember_default(self) -> "Finding":
        if self.default_severity is None:
            self.default_severity = self.severity
        return self

    @property
    def blocks(self) -> bool:
        return self.severity >= BLOCKS_AT


class Reason(BaseModel):
    """Why a tool sits in Tier 1 or 2: what it can touch. Not an issue, so no severity."""

    rule: str
    tier: Tier
    message: str
    evidence: Ref | None = None


class SimilarTool(BaseModel):
    """An approved tool that looks like the one being checked. Advisory only."""

    id: str
    name: str
    team: str
    owner: str
    level: Literal["likely-duplicate", "related"]
    score: float
    purpose: float
    systems: float | None  # None when neither tool uses a connector
    implementation: float | None  # None when the tools are different types or languages


class CheckOutcome(BaseModel):
    """One of the five checks, always reported, including when it did not run."""

    key: CheckName
    name: str
    status: Literal["Passed", "Failed", "Not verified", "Not run", "Not applicable", "Needs sign-off", "No high-risk match"]
    detail: str = ""


class SimilarVerdict(BaseModel):
    """The compare agent's read of one similar tool: what is the same, what differs, and what to do. Advisory."""

    name: str
    verdict: Literal["same-job", "partial-overlap", "different"]
    same: list[str] = Field(default_factory=list)
    differences: list[str] = Field(default_factory=list)
    recommendation: Literal["reuse", "extend", "separate"]
    how_to_reuse: str = ""


class BehaviourTag(BaseModel):
    """One thing the code does, labelled by the tagging agent from a closed vocabulary. Kept only if its quote is in the tool."""

    tag: str  # an id from data/tags/vocabulary.yaml
    attr: str = ""  # for sends.external_service: the destination the model saw
    citation: Citation
    corroborated_by: str | None = None  # a deterministic fact on the same line, when there is one


class Destination(BaseModel):
    """A host the code connects to, found by reading the code (never by running it), and the region it is hosted in."""

    host: str
    kind: Literal["api", "db"]
    location: str  # file:line where the address is written
    region: str | None = None  # None: could not be determined. "approved": a company connector or allowlisted host, governed by policy, not by this check
    how: str = ""  # how the region was found: hostname hint, ip range, demo map, or why it could not be
    ips: list[str] = Field(default_factory=list)


class Unverified(BaseModel):
    """An obligation the gate could not confirm or deny. Not a pass and not a violation."""

    region: str
    rule: str
    message: str
    evidence: Ref | None = None


class Decision(BaseModel):
    access: list[Reason] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)
    regions: list[str] = Field(default_factory=list)  # regions the tool is meant for
    similar: list[SimilarTool] = Field(default_factory=list)
    compare: list[SimilarVerdict] = Field(default_factory=list)  # the compare agent's look at up to 10 similar tools
    ai_layer: str | None = None  # which reviewer ran; None when the AI review was off
    trace_id: str | None = None  # the Langfuse trace for this check, when tracing is on
    policies: list[str] = Field(default_factory=list)  # company and team policies this tool was checked against
    tags: list[BehaviourTag] = Field(default_factory=list)  # verified behaviour tags (empty when the tagging agent is off)
    destinations: list[Destination] = Field(default_factory=list)  # hosts and databases the code connects to, with their regions
    unverified: list[Unverified] = Field(default_factory=list)  # obligations nothing could confirm or deny
    tag_coverage: str | None = None  # for example "3 of 3 chunks tagged"; None when tagging was off
    ai_act: Assessment | None = None  # the EU AI Act decision record; None when the check did not apply or was off
    ai_act_note: str = ""  # why the check ran, or why it did not apply
    model_calls: list[Ref] = Field(default_factory=list)  # lines of code that call an AI model
    personal_tables: list[Ref] = Field(default_factory=list)  # tables with personal data that the code queries

    def checks(self) -> list[CheckOutcome]:
        """The five checks, each reported even when it found nothing. Failed means a finding of Medium or above."""
        outcomes = []
        for key, name in CHECK_TITLES:
            if key == "aiact":
                outcomes.append(self._ai_act_check(name))
                continue
            found = [f for f in self.findings if f.check == key]
            counts = ", ".join(f"{n} {label}" for label in ("Blocker", "High", "Medium", "Low", "Info") if (n := sum(f.severity.label == label for f in found)))
            if key == "ai" and self.ai_layer is None:
                outcomes.append(CheckOutcome(key=key, name=name, status="Not run", detail="no model looked at this tool"))
                continue
            failed = any(f.severity >= Severity.MEDIUM for f in found)
            detail = counts if failed else (f"{counts} (minor)" if counts else "")
            unknown = self.unverified if key == "law" else []
            if unknown and not failed:  # a failure outranks "could not verify"
                note = f"{len(unknown)} could not be verified: {unknown[0].message}" + (" ..." if len(unknown) > 1 else "")
                outcomes.append(CheckOutcome(key=key, name=name, status="Not verified", detail=f"{detail}; {note}" if detail else note))
                continue
            if key == "policy" and self.policies:
                detail = f"checked against {', '.join(self.policies)}" + (f"; {detail}" if detail else "")
            outcomes.append(CheckOutcome(key=key, name=name, status="Failed" if failed else "Passed", detail=detail))
        return outcomes

    def _ai_act_check(self, name: str) -> CheckOutcome:
        """Never "Passed": the check finds a high-risk match or it does not, and that is all it can say."""
        if self.ai_act is None:
            return CheckOutcome(key="aiact", name=name, status="Not applicable" if self.ai_act_note else "Not run", detail=self.ai_act_note)
        v = self.ai_act.verdict
        status = {"prohibited": "Failed", "high_risk": "Needs sign-off", "needs_human": "Not verified", "not_high_risk": "No high-risk match"}[v.result]
        detail = ", ".join(c.ref for c in self.ai_act.citations) or "; ".join(v.human_reasons)
        return CheckOutcome(key="aiact", name=name, status=status, detail=detail)

    @property
    def tier(self) -> Tier:
        if any(f.blocks for f in self.findings if f.region is None):
            return Tier.BLOCKED
        return max((r.tier for r in self.access), default=Tier.TIER_0)

    def region_status(self, region: str) -> Literal["ok", "review", "blocked"]:
        worst = max((f.severity for f in self.findings if f.region == region), default=Severity.INFO)
        undecided = region == "eu" and self.ai_act is not None and self.ai_act.verdict.result == "needs_human" and not self.ai_act.sign_off
        return "blocked" if worst >= BLOCKS_AT else "review" if worst >= Severity.MEDIUM or undecided else "ok"

    def summary(self) -> str:
        """One line that cannot read as a contradiction: the tier, then where the tool can be used."""
        if self.tier is Tier.BLOCKED or not self.regions:
            return self.tier.label
        groups = [("ok", "approvable in"), ("review", "review"), ("blocked", "blocked in")]
        parts = [f"{label}: {', '.join(r.upper() for r in self.regions if self.region_status(r) == status)}" for status, label in groups if any(self.region_status(r) == status for r in self.regions)]
        return f"{self.tier.label} ({' · '.join(parts)})"

    @property
    def block_reason(self) -> str | None:
        """Why this tool cannot be approved, or None if it can."""
        if self.tier is Tier.BLOCKED:
            return "Blocked: the builder must fix it and resubmit"
        if self.regions and all(self.region_status(r) == "blocked" for r in self.regions):
            return "Blocked in every region it is meant for: the builder must fix it and resubmit"
        return None
