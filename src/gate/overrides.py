from collections.abc import Callable
from dataclasses import dataclass

from gate.models import BehaviourTag, Finding, Manifest, Ref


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


# behaviour tag -> (manifest field it corrects, how). Same one-way rule: it can only switch an obligation on.
_TAG_CORRECTIONS: dict[str, tuple[str, Callable[[Manifest], Manifest]]] = {
    "handles.personal_data": ("personal_data", _personal_data),
    "decides.about_person": ("privacy.automated_decision", _automated_decision),
}


def overrides_from_tags(tags: list[BehaviourTag]) -> list[FactOverride]:
    """Only ever called with tags that passed the quote check. One override per field, from the first tag that shows it."""
    out: list[FactOverride] = []
    done: set[str] = set()
    for t in tags:
        if (c := _TAG_CORRECTIONS.get(t.tag)) and c[0] not in done:
            done.add(c[0])
            out.append(FactOverride(c[0], t.citation.location, f"tag:{t.tag}", c[1]))
    return out


def overrides_from_tables(found: list[Ref]) -> list[FactOverride]:
    """A query on a table listed as holding personal data. One override, from the first such table."""
    return [FactOverride("personal_data", r.location, f"table:{r.value.split()[0]}", _personal_data) for r in found[:1]]
