from collections.abc import Callable
from dataclasses import dataclass

from gate.models import Decision, Facts, Finding, Manifest, Reason, Ref, Severity, Tier
from gate.policy import Policy

Hit = tuple[str, Ref | None]
Check = Callable[[Manifest, Facts, Policy], list[Hit]]


@dataclass(frozen=True)
class FindingRule:
    """Something wrong with the tool. The severity is a default the reviewer can change."""

    id: str
    severity: Severity
    check: Check


@dataclass(frozen=True)
class AccessRule:
    """Something the tool can touch. Sets its tier; not an issue."""

    id: str
    tier: Tier
    check: Check


@dataclass(frozen=True)
class RuleSet:
    findings: list[FindingRule]
    access: list[AccessRule]

    def evaluate(self, manifest: Manifest, facts: Facts, policy: Policy) -> Decision:
        """Every matching rule is kept. Tier comes from the Decision: no match means Tier 0."""
        return Decision(
            access=[Reason(rule=r.id, tier=r.tier, message=msg, evidence=ref) for r in self.access for msg, ref in r.check(manifest, facts, policy)],
            findings=[Finding(rule=r.id, severity=r.severity, message=msg, evidence=ref) for r in self.findings for msg, ref in r.check(manifest, facts, policy)],
        )


def _secrets(m: Manifest, f: Facts, p: Policy) -> list[Hit]:
    return [("Secret found in the tool", r) for r in f.secrets]


def _unapproved_writes(m: Manifest, f: Facts, p: Policy) -> list[Hit]:
    return [(f"Write to {r.value} has no approval step on this path", r) for r in f.unapproved_writes]


def _unapproved_connectors(m: Manifest, f: Facts, p: Policy) -> list[Hit]:
    ok = p.connector_ids()
    used = [(f"Uses connector {r.value}, which is not approved", r) for r in f.connectors_used if r.value not in ok]
    declared = [(f"Declares connector {c}, which is not approved", None) for c in m.connectors if c not in ok]
    return used + declared


def _egress_off_allowlist(m: Manifest, f: Facts, p: Policy) -> list[Hit]:
    return [(f"Calls {r.value}, which is not on the egress allowlist", r) for r in f.egress if r.value not in p.egress_allowlist]


def _undeclared_egress(m: Manifest, f: Facts, p: Policy) -> list[Hit]:
    return [(f"Calls {r.value}, which the manifest does not declare", r) for r in f.egress if r.value not in m.egress]


def _undeclared_writes(m: Manifest, f: Facts, p: Policy) -> list[Hit]:
    return [(f"Writes via {r.value}, but the manifest declares no writes", r) for r in f.writes] if not m.writes else []


def _risky_calls(m: Manifest, f: Facts, p: Policy) -> list[Hit]:
    return [("Runs shell commands or eval", r) for r in f.risky_calls]


def _unreviewed_steps(m: Manifest, f: Facts, p: Policy) -> list[Hit]:
    return [(f"Step of type {r.value} cannot be checked: a person must look at what it sends", r) for r in f.unreviewed_steps]


def _unknown_owner(m: Manifest, f: Facts, p: Policy) -> list[Hit]:
    return [] if m.owner in p.people else [(f"Owner {m.owner} is not in the org roster", None)]


def _declared_writes(m: Manifest, f: Facts, p: Policy) -> list[Hit]:
    return [(f"Declares writes: {', '.join(m.writes)}", None)] if m.writes else []


def _personal_data(m: Manifest, f: Facts, p: Policy) -> list[Hit]:
    return [("Handles personal data", None)] if m.personal_data else []


def _sensitive_class(m: Manifest, f: Facts, p: Policy) -> list[Hit]:
    return [(f"Data class is {m.data_class}", None)] if m.data_class in {"confidential", "restricted"} else []


def _llm_with_company_data(m: Manifest, f: Facts, p: Policy) -> list[Hit]:
    return [("Sends company data to an external LLM", None)] if m.llm.used and m.data_class != "public" else []


def _reads_internal(m: Manifest, f: Facts, p: Policy) -> list[Hit]:
    return [("Reads internal systems through approved connectors", None)] if m.connectors or f.connectors_used else []


DEFAULT_RULES = RuleSet(
    findings=[
        FindingRule("secret", Severity.BLOCKER, _secrets),
        FindingRule("unapproved-write", Severity.BLOCKER, _unapproved_writes),
        FindingRule("unapproved-connector", Severity.HIGH, _unapproved_connectors),
        FindingRule("egress-allowlist", Severity.HIGH, _egress_off_allowlist),
        FindingRule("undeclared-write", Severity.HIGH, _undeclared_writes),
        FindingRule("risky-call", Severity.HIGH, _risky_calls),
        FindingRule("unknown-owner", Severity.HIGH, _unknown_owner),
        FindingRule("undeclared-egress", Severity.MEDIUM, _undeclared_egress),
        FindingRule("unreviewed-step", Severity.MEDIUM, _unreviewed_steps),
    ],
    access=[
        AccessRule("declared-write", Tier.TIER_2, _declared_writes),
        AccessRule("personal-data", Tier.TIER_2, _personal_data),
        AccessRule("sensitive-data", Tier.TIER_2, _sensitive_class),
        AccessRule("llm-company-data", Tier.TIER_2, _llm_with_company_data),
        AccessRule("reads-internal", Tier.TIER_1, _reads_internal),
    ],
)
