from collections.abc import Callable
from dataclasses import dataclass

from gate.models import Finding, Manifest


def _automated_decision(m: Manifest) -> Manifest:
    return m.model_copy(update={"privacy": m.privacy.model_copy(update={"automated_decision": True})})


def _personal_data(m: Manifest) -> Manifest:
    return m.model_copy(update={"personal_data": True})


# AI finding rule -> (manifest field it corrects, how to correct it)
_CORRECTIONS: dict[str, tuple[str, Callable[[Manifest], Manifest]]] = {
    "ai-automated-decision": ("privacy.automated_decision", _automated_decision),
    "ai-personal-data": ("personal_data", _personal_data),
}


@dataclass(frozen=True)
class FactOverride:
    """A declared fact the tool's own code contradicts."""

    field: str
    location: str  # file:line the AI quoted, already verified
    rule: str
    apply: Callable[[Manifest], Manifest]


def overrides_from(verified: list[Finding]) -> list[FactOverride]:
    """Only ever called with findings that passed the citation check: an unverified claim must never change a decision."""
    return [FactOverride(field, f.evidence.location, f.rule, apply) for f in verified if f.evidence and (c := _CORRECTIONS.get(f.rule)) for field, apply in [c]]
