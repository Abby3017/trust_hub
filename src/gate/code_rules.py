"""Country-law rules that read what the CODE does (resolved destinations and behaviour tags), not only what the manifest says.

They live in the same rule packs as the manifest rules, so Legal reads and signs one file per country. The pack says which rule applies and how severe it is;
the functions here only test it. A rule can end three ways: a finding, an Unverified (could not be confirmed either way), or nothing."""

from collections.abc import Callable
from dataclasses import dataclass, field

from gate.models import BehaviourTag, Destination, Finding, Law, Manifest, Ref, Severity, Unverified, parse_severity
from gate.regions import CheckSpec, RegionPack

NOT_A_PLACE = {"approved", "internal"}  # company connectors and private addresses: policy governs them, not a transfer rule


@dataclass(frozen=True)
class CodeEvidence:
    tags: list[BehaviourTag] = field(default_factory=list)
    destinations: list[Destination] = field(default_factory=list)
    tag_partial: bool = False  # the tagging agent only saw part of the tool
    tag_coverage: str = ""


Outcome = tuple[list[tuple[str, Severity, Ref]], list[tuple[str, Ref | None]]]  # (findings, unverified), as (message, severity, evidence)


def _destination_transfer(m: Manifest, pack: RegionPack, spec: CheckSpec, ev: CodeEvidence) -> Outcome:
    """Personal data goes to a place the code reveals. The manifest-based transfer rule already covers the places the manifest declares, so this one
    only speaks about places the manifest does NOT declare: the contradiction between what is claimed and what the code connects to."""
    found: list[tuple[str, Severity, Ref]] = []
    unknown: list[tuple[str, Ref | None]] = []
    if not m.personal_data:
        return found, unknown
    declared = {m.privacy.data_location} | ({m.llm.endpoint_region} if m.llm.used else set())
    declared.discard(None)
    accepted = m.privacy.transfer_mechanism in pack.accepted_mechanisms
    for d in ev.destinations:
        if d.region in NOT_A_PLACE:
            continue
        ref = Ref(value=d.host, location=d.location, layer="destination-check")
        if d.region is None:
            unknown.append((f"Cannot tell where {d.host} ({d.kind}) is hosted: {d.how}", ref))
        elif d.region not in declared:
            where = ", ".join(sorted(declared)) or "no location"
            if d.region not in pack.free_flow and not accepted:
                found.append((f"Code connects to {d.host} ({d.kind}) hosted in {d.region} ({d.how}); the manifest declares {where} and no accepted transfer mechanism", spec.severity, ref))
            else:
                found.append((f"Code connects to {d.host} ({d.kind}) hosted in {d.region} ({d.how}), but the manifest declares {where}", parse_severity(spec.params.get("mismatch_severity", "medium")), ref))
    located = {d.location for d in ev.destinations}
    for t in ev.tags:  # the model saw data going out, but no address could be read from the code (for example a URL built at run time)
        if t.tag == "sends.external_service" and t.citation.location not in located:
            unknown.append((f"Code sends data to an external service at {t.citation.location} but no address could be read from it", Ref(value=t.citation.quote, location=t.citation.location, layer="tag-agent")))
    return found, unknown


CODE_CHECKS: dict[str, Callable[[Manifest, RegionPack, CheckSpec, CodeEvidence], Outcome]] = {"destination_transfer": _destination_transfer}


def evaluate_code_rules(manifest: Manifest, packs: dict[str, RegionPack], ev: CodeEvidence) -> tuple[list[Finding], list[Unverified]]:
    """Findings and unverified obligations from the code-reading rules, for every region the tool is meant for."""
    findings: list[Finding] = []
    unverified: list[Unverified] = []
    for region in manifest.regions:
        pack = packs.get(region)
        if pack is None:
            continue  # evaluate_regions already reports a missing pack
        for spec in pack.checks:
            check = CODE_CHECKS.get(spec.kind)
            if check is None:
                continue
            hits, unknown = check(manifest, pack, spec, ev)
            law = Law(pack=pack.name, pack_version=pack.version, pack_status=pack.status, ref=spec.ref, provision=spec.provision, requirement=spec.requirement, url=spec.url)
            for message, severity, ref in hits:
                findings.append(Finding(check="law", rule=spec.id, severity=severity, default_severity=spec.severity, message=message, evidence=ref, region=region, law=law, triggered_by=f"code reading @ {ref.location}"))
            unverified += [Unverified(region=region, rule=spec.id, message=message, evidence=ref) for message, ref in unknown]
        if ev.tag_partial:
            unverified.append(Unverified(region=region, rule="TAG-COVERAGE", message=f"Only part of the tool was read for behaviour ({ev.tag_coverage})"))
    return findings, unverified


def corroborate(tags: list[BehaviourTag], destinations: list[Destination]) -> list[BehaviourTag]:
    """Note where a deterministic fact on the same line agrees with a tag. Shown to the reader; it does not change a severity."""
    by_line = {d.location: d for d in destinations}
    return [t.model_copy(update={"corroborated_by": f"static: connects to {by_line[t.citation.location].host}"}) if t.tag == "sends.external_service" and t.citation.location in by_line else t for t in tags]
