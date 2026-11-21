import json
from pathlib import Path

from pydantic import BaseModel, Field


class Connector(BaseModel):
    id: str
    host: str
    access: str  # "read" | "write"


class Policy(BaseModel):
    """Org facts the rules need: who exists, which connectors are approved."""

    people: set[str]
    connectors: list[Connector]
    egress_allowlist: set[str] = Field(default_factory=set)

    def connector_ids(self) -> set[str]:
        return {c.id for c in self.connectors}

    def knows_host(self, host: str) -> bool:
        return any(c.host == host for c in self.connectors)

    def connector_for(self, host: str, access: str) -> Connector | None:
        return next((c for c in self.connectors if c.host == host and c.access == access), None)


def load_policy(data_dir: Path) -> Policy:
    org = json.loads((data_dir / "org.json").read_text())
    conns = json.loads((data_dir / "connectors.json").read_text())
    return Policy(
        people=set(org["people"]),
        connectors=conns["connectors"],
        egress_allowlist=set(conns["egress_allowlist"]),
    )
