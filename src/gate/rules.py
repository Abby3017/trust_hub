from collections.abc import Callable
from dataclasses import dataclass

from gate.models import Decision, Facts, Manifest, Reason, Ref, Tier
from gate.policy import Policy

Hit = tuple[str, Ref | None]
Check = Callable[[Manifest, Facts, Policy], list[Hit]]


@dataclass(frozen=True)
class Rule:
    id: str
    tier: Tier
    check: Check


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


def _ai_findings(m: Manifest, f: Facts, p: Policy) -> list[Hit]:
    return [(f"AI review: {r.value}", r) for r in f.ai_findings]


def _risky_calls(m: Manifest, f: Facts, p: Policy) -> list[Hit]:
    return [("Runs shell commands or eval", r) for r in f.risky_calls]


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


DEFAULT_RULES: list[Rule] = [
    Rule("secret", Tier.BLOCKED, _secrets),
    Rule("unapproved-write", Tier.BLOCKED, _unapproved_writes),
    Rule("unapproved-connector", Tier.BLOCKED, _unapproved_connectors),
    Rule("egress-allowlist", Tier.BLOCKED, _egress_off_allowlist),
    Rule("undeclared-egress", Tier.BLOCKED, _undeclared_egress),
    Rule("undeclared-write", Tier.BLOCKED, _undeclared_writes),
    Rule("risky-call", Tier.BLOCKED, _risky_calls),
    Rule("ai-finding", Tier.BLOCKED, _ai_findings),
    Rule("unknown-owner", Tier.BLOCKED, _unknown_owner),
    Rule("declared-write", Tier.TIER_2, _declared_writes),
    Rule("personal-data", Tier.TIER_2, _personal_data),
    Rule("sensitive-data", Tier.TIER_2, _sensitive_class),
    Rule("llm-company-data", Tier.TIER_2, _llm_with_company_data),
    Rule("reads-internal", Tier.TIER_1, _reads_internal),
]


def evaluate(rules: list[Rule], manifest: Manifest, facts: Facts, policy: Policy) -> Decision:
    """All matching reasons are kept; the highest tier wins; no match means Tier 0."""
    reasons = [
        Reason(rule=rule.id, tier=rule.tier, message=message, evidence=ref)
        for rule in rules
        for message, ref in rule.check(manifest, facts, policy)
    ]
    return Decision(tier=max((r.tier for r in reasons), default=Tier.TIER_0), reasons=reasons)
