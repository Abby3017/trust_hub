from enum import IntEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Tier(IntEnum):
    TIER_0 = 0
    TIER_1 = 1
    TIER_2 = 2
    BLOCKED = 3

    @property
    def label(self) -> str:
        return "Blocked" if self is Tier.BLOCKED else f"Tier {self.value}"


class Llm(BaseModel):
    used: bool = False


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


class Reason(BaseModel):
    rule: str
    tier: Tier
    message: str
    evidence: Ref | None = None


class Decision(BaseModel):
    tier: Tier
    reasons: list[Reason]
