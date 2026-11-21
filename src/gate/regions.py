from collections.abc import Callable
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

from gate.models import Manifest, RegionFinding, RegionResult

Effect = Literal["block", "review"]
Violation = tuple[str, Effect]


class CheckSpec(BaseModel):
    id: str
    kind: str
    title: str
    ref: str
    url: str
    effect: Effect
    params: dict = Field(default_factory=dict)


class RegionPack(BaseModel):
    """One jurisdiction's rules, written as data so Legal can own and change them."""

    region: str
    name: str
    version: str
    free_flow: set[str]  # places personal data may go with no extra mechanism
    accepted_mechanisms: set[str]
    special_categories: set[str]
    checks: list[CheckSpec]


Check = Callable[[Manifest, RegionPack, CheckSpec], Violation | None]


def _transfer(m: Manifest, pack: RegionPack, spec: CheckSpec) -> Violation | None:
    if not m.personal_data:
        return None
    places = [m.privacy.data_location] + ([m.llm.endpoint_region] if m.llm.used else [])
    if None in places:
        return "Where the data is processed is not declared", spec.effect
    outside = sorted(set(places) - pack.free_flow)
    if outside and m.privacy.transfer_mechanism not in pack.accepted_mechanisms:
        mechanism = m.privacy.transfer_mechanism or "none"
        return f"Personal data goes to {', '.join(outside)}; transfer mechanism '{mechanism}' is not accepted here", spec.effect
    return None


def _lawful_basis(m: Manifest, pack: RegionPack, spec: CheckSpec) -> Violation | None:
    return ("No lawful basis declared", spec.effect) if m.personal_data and not m.privacy.lawful_basis else None


def _special_category_dpia(m: Manifest, pack: RegionPack, spec: CheckSpec) -> Violation | None:
    special = sorted(set(m.privacy.categories) & pack.special_categories)
    if m.personal_data and special and not m.privacy.dpia_ref:
        return f"Special-category data ({', '.join(special)}) and no DPIA reference", spec.effect
    return None


def _retention(m: Manifest, pack: RegionPack, spec: CheckSpec) -> Violation | None:
    return ("No retention period declared", spec.effect) if m.personal_data and m.privacy.retention_days is None else None


def _automated_decision(m: Manifest, pack: RegionPack, spec: CheckSpec) -> Violation | None:
    p = m.privacy
    if not p.automated_decision or p.human_review:
        return None
    special = set(p.categories) & pack.special_categories
    if spec.params.get("block_if_special_category") and special:
        return "Decides things about people with no human review, using special-category data", "block"
    return "Decides things about people with no human review", spec.effect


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


def evaluate_regions(manifest: Manifest, packs: dict[str, RegionPack]) -> list[RegionResult]:
    """One result per region the tool is meant for. A region with no pack is never silently approved."""
    results = []
    for region in manifest.regions:
        pack = packs.get(region)
        if pack is None:
            note = RegionFinding(rule="NO-PACK", title="No rule pack for this region", ref="-", url="", effect="review", message=f"No rules loaded for '{region}'")
            results.append(RegionResult(region=region, status="review", findings=[note]))
            continue
        findings = []
        for spec in pack.checks:
            if hit := CHECKS[spec.kind](manifest, pack, spec):
                message, effect = hit
                findings.append(RegionFinding(rule=spec.id, title=spec.title, ref=spec.ref, url=spec.url, effect=effect, message=message))
        status = "blocked" if any(f.effect == "block" for f in findings) else "review" if findings else "ok"
        results.append(RegionResult(region=region, status=status, findings=findings))
    return results
