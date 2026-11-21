from gate.models import Facts, Ref
from gate.policy import Policy

WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def facts_for_call(policy: Policy, host: str, method: str, location: str, layer: str) -> Facts:
    """Turn 'this tool calls host X with method Y' into facts, the same way for every artifact type."""
    access = "write" if method.upper() in WRITE_METHODS else "read"
    if not policy.knows_host(host):
        return Facts(egress=[Ref(value=host, location=location, layer=layer)])
    connector = policy.connector_for(host, access)
    # A call with no matching approved connector gets a synthetic id, which the rules reject.
    ref = Ref(value=connector.id if connector else f"{access}:{host}", location=location, layer=layer)
    return Facts(connectors_used=[ref], writes=[ref] if access == "write" else [])
