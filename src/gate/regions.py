import re
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, model_validator

from gate.models import Finding, Law, Manifest, Severity, SeverityLevel, parse_severity

Violation = tuple[str, Severity]


class CheckSpec(BaseModel):
    id: str
    kind: str
    severity: SeverityLevel  # default; the reviewer can change it on a finding
    title: str
    ref: str  # citation, e.g. "GDPR Art. 44-46"
    provision: str  # what that provision is about
    requirement: str  # what it requires, in plain words
    url: str  # where the text can be read
    marker: str  # text that must appear on that page: used to check the source
    params: dict = Field(default_factory=dict)


class RegionPack(BaseModel):
    """One jurisdiction's rules, written as data so Legal can own and change them."""

    region: str
    name: str
    version: str
    status: Literal["draft", "approved"]  # approved only once Legal has signed it off
    reviewed_by: str | None = None
    reviewed_on: str | None = None
    free_flow: set[str]  # places personal data may go with no extra mechanism
    accepted_mechanisms: set[str]
    special_categories: set[str]
    checks: list[CheckSpec]

    @model_validator(mode="after")
    def _approval_needs_a_named_reviewer(self) -> "RegionPack":
        if self.status == "approved" and not (self.reviewed_by and self.reviewed_on):
            raise ValueError(f"pack '{self.region}' is marked approved without reviewed_by and reviewed_on")
        return self


Check = Callable[[Manifest, RegionPack, CheckSpec], Violation | None]


def _transfer(m: Manifest, pack: RegionPack, spec: CheckSpec) -> Violation | None:
    if not m.personal_data:
        return None
    places = [m.privacy.data_location] + ([m.llm.endpoint_region] if m.llm.used else [])
    if None in places:
        return "Where the data is processed is not declared", spec.severity
    outside = sorted(set(places) - pack.free_flow)
    if outside and m.privacy.transfer_mechanism not in pack.accepted_mechanisms:
        mechanism = m.privacy.transfer_mechanism or "none"
        return f"Personal data goes to {', '.join(outside)}; transfer mechanism '{mechanism}' is not accepted here", spec.severity
    return None


def _lawful_basis(m: Manifest, pack: RegionPack, spec: CheckSpec) -> Violation | None:
    return ("No lawful basis declared", spec.severity) if m.personal_data and not m.privacy.lawful_basis else None


def _special_category_dpia(m: Manifest, pack: RegionPack, spec: CheckSpec) -> Violation | None:
    special = sorted(set(m.privacy.categories) & pack.special_categories)
    if m.personal_data and special and not m.privacy.dpia_ref:
        return f"Special-category data ({', '.join(special)}) and no DPIA reference", spec.severity
    return None


def _retention(m: Manifest, pack: RegionPack, spec: CheckSpec) -> Violation | None:
    return ("No retention period declared", spec.severity) if m.personal_data and m.privacy.retention_days is None else None


def _automated_decision(m: Manifest, pack: RegionPack, spec: CheckSpec) -> Violation | None:
    p = m.privacy
    if not p.automated_decision or p.human_review:
        return None
    if "special_category_severity" in spec.params and set(p.categories) & pack.special_categories:
        return "Decides things about people with no human review, using special-category data", parse_severity(spec.params["special_category_severity"])
    return "Decides things about people with no human review", spec.severity


CHECKS: dict[str, Check] = {
    "transfer": _transfer,
    "lawful_basis": _lawful_basis,
    "special_category_dpia": _special_category_dpia,
    "retention": _retention,
    "automated_decision": _automated_decision,
}


def load_packs(data_dir: Path) -> dict[str, RegionPack]:
    packs = [RegionPack.model_validate(yaml.safe_load(f.read_text())) for f in sorted((data_dir / "policy-packs").glob("*.yaml"))]
    return {p.region: p for p in packs}


def evaluate_regions(manifest: Manifest, packs: dict[str, RegionPack]) -> list[Finding]:
    """Country-law findings for every region the tool is meant for. A region with no pack is never silently approved."""
    findings: list[Finding] = []
    for region in manifest.regions:
        pack = packs.get(region)
        if pack is None:
            findings.append(Finding(check="law", rule="NO-PACK", severity=Severity.MEDIUM, message=f"No rules loaded for region '{region}'", region=region))
            continue
        for spec in pack.checks:
            if spec.kind not in CHECKS:  # rules that read the code, not the manifest, are run by code_rules.py
                continue
            if hit := CHECKS[spec.kind](manifest, pack, spec):
                message, severity = hit
                law = Law(pack=pack.name, pack_version=pack.version, pack_status=pack.status, ref=spec.ref, provision=spec.provision, requirement=spec.requirement, url=spec.url)
                findings.append(Finding(check="law", rule=spec.id, severity=severity, default_severity=spec.severity, message=message, region=region, law=law))
    return findings


def fetch_page(url: str) -> str:
    with urllib.request.urlopen(url, timeout=20) as response:
        html = response.read().decode("utf-8", errors="replace")
    return " ".join(re.sub(r"<[^>]+>", " ", html).split())


def verify_sources(pack: RegionPack, fetch: Callable[[str], str] = fetch_page) -> list[str]:
    """Check that each rule's cited page loads and still contains the provision it names."""
    problems = []
    for spec in pack.checks:
        try:
            page = fetch(spec.url)
        except Exception as exc:  # network or HTTP errors: report, do not crash
            problems.append(f"{spec.id}: could not load {spec.url} ({exc})")
            continue
        if spec.marker.lower() not in page.lower():
            problems.append(f"{spec.id}: {spec.url} does not contain '{spec.marker}'")
    return problems
