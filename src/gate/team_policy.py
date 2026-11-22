from collections.abc import Callable
from pathlib import Path

import yaml
from pydantic import BaseModel, Field, model_validator

from gate.models import Facts, Finding, Manifest, PolicyRef, SeverityLevel

COMPANY = "company"


class PolicyCheck(BaseModel):
    id: str
    kind: str
    severity: SeverityLevel  # default; the reviewer can change it on a finding
    title: str
    source: str  # the policy document and section
    requirement: str
    params: dict = Field(default_factory=dict)


class PolicyPack(BaseModel):
    """One policy document as data, so its owner can read and change it. scope is 'company' or a team name."""

    scope: str
    name: str
    owner: str
    version: str
    status: str  # draft or approved
    reviewed_by: str | None = None
    reviewed_on: str | None = None
    checks: list[PolicyCheck]

    @model_validator(mode="after")
    def _approval_needs_a_named_reviewer(self) -> "PolicyPack":
        if self.status == "approved" and not (self.reviewed_by and self.reviewed_on):
            raise ValueError(f"policy '{self.scope}' is marked approved without reviewed_by and reviewed_on")
        return self


Check = Callable[[Manifest, Facts, PolicyCheck], str | None]


def _personal_data_class(m: Manifest, f: Facts, spec: PolicyCheck) -> str | None:
    classes = spec.params["classes"]
    if m.personal_data and m.data_class not in classes:
        return f"Handles personal data but is classed {m.data_class}; policy requires {' or '.join(classes)}"
    return None


def _write_class(m: Manifest, f: Facts, spec: PolicyCheck) -> str | None:
    classes = spec.params["classes"]
    if (m.writes or f.writes) and m.data_class not in classes:
        return f"Writes to a system of record but is classed {m.data_class}; policy requires {' or '.join(classes)}"
    return None


def _no_writes(m: Manifest, f: Facts, spec: PolicyCheck) -> str | None:
    if m.writes or f.writes:
        via = f.writes[0].value if f.writes else m.writes[0]
        return f"Writes to a system of record (via {via}), which this team's tools may not do"
    return None


def _approved_write_paths(m: Manifest, f: Facts, spec: PolicyCheck) -> str | None:
    """Company data may only be changed through approved processes. A direct database write, or any write path not on the list, is flagged."""
    allowed = spec.params["allowed"]
    paths = [r.value for r in f.writes] or list(m.writes)
    bad = sorted({p for p in [*paths, *m.writes] if p not in allowed})
    verb = "is not an approved write process" if len(bad) == 1 else "are not approved write processes"
    return f"Writes via {', '.join(bad)}, which {verb} (allowed: {', '.join(allowed)})" if bad else None


def _llm_regions(m: Manifest, f: Facts, spec: PolicyCheck) -> str | None:
    allowed = spec.params["regions"]
    if m.llm.used and m.llm.endpoint_region not in allowed:
        where = m.llm.endpoint_region or "an undeclared region"
        return f"Sends data to an AI model hosted in {where}; policy allows only {' or '.join(r.upper() for r in allowed)}"
    return None


CHECKS: dict[str, Check] = {"personal_data_class": _personal_data_class, "write_class": _write_class, "no_writes": _no_writes, "approved_write_paths": _approved_write_paths, "llm_regions": _llm_regions}


def load_policies(data_dir: Path) -> dict[str, PolicyPack]:
    packs = [PolicyPack.model_validate(yaml.safe_load(f.read_text())) for f in sorted((data_dir / "team-policies").glob("*.yaml"))]
    return {p.scope: p for p in packs}


def applicable(team: str, packs: dict[str, PolicyPack]) -> list[PolicyPack]:
    """The company policy applies to everyone; a team policy only to that team (and only some teams have one)."""
    return [packs[scope] for scope in (COMPANY, team) if scope in packs]


def evaluate_policies(manifest: Manifest, facts: Facts, packs: dict[str, PolicyPack]) -> list[Finding]:
    findings = []
    for pack in applicable(manifest.team, packs):
        for spec in pack.checks:
            if message := CHECKS[spec.kind](manifest, facts, spec):
                ref = PolicyRef(pack=pack.name, scope=pack.scope, owner=pack.owner, version=pack.version, status=pack.status, source=spec.source, requirement=spec.requirement)
                findings.append(Finding(check="policy", rule=spec.id, severity=spec.severity, message=message, policy=ref))
    return findings
