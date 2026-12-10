"""Where is a host? Pure lookups: no network, no files written. The DNS question itself is asked by worker.py."""

import ipaddress
import json
import re
from pathlib import Path

# Region codes the rule packs understand: eu, uk, us. A cloud region outside those keeps its own name and is never "free flow".
_AWS_EXCEPTIONS = {"eu-west-2": "uk", "eu-central-2": "ch"}  # London is the UK, Zurich is Switzerland: neither is the EU
_GCP_EXCEPTIONS = {"europe-west2": "uk", "europe-west6": "ch"}
_AZURE = {
    "eu": "westeurope northeurope francecentral francesouth germanywestcentral germanynorth swedencentral swedensouth norwayeast norwaywest polandcentral italynorth spaincentral",
    "uk": "uksouth ukwest",
    "ch": "switzerlandnorth switzerlandwest",
    "us": "eastus eastus2 westus westus2 westus3 centralus northcentralus southcentralus westcentralus",
}
_AZURE_REGION = {name: code for code, names in _AZURE.items() for name in names.split()}
_AWS_HINT = re.compile(r"(?<![a-z0-9])((?:us|eu|ap|sa|ca|me|af|il|mx)-(?:gov-)?[a-z]+-\d)(?![a-z0-9])")
_GCP_HINT = re.compile(r"(?<![a-z0-9])((?:us|europe|asia|australia|southamerica|northamerica|me|africa)-[a-z]+\d+)(?![a-z0-9])")


def aws_region(code: str) -> str:
    if code in _AWS_EXCEPTIONS:
        return _AWS_EXCEPTIONS[code]
    return "eu" if code.startswith("eu-") else "us" if code.startswith("us-") else code


def gcp_region(code: str) -> str:
    if code in _GCP_EXCEPTIONS:
        return _GCP_EXCEPTIONS[code]
    return "eu" if code.startswith("europe-") else "us" if code.startswith("us-") else code


def hint(host: str) -> tuple[str, str] | None:
    """A region written in the hostname itself, for example db1.abc.eu-west-1.rds.amazonaws.com. Returns (region, how)."""
    if m := _AWS_HINT.search(host):
        return aws_region(m.group(1)), f"hostname names AWS region {m.group(1)}"
    if m := _GCP_HINT.search(host):
        return gcp_region(m.group(1)), f"hostname names Google Cloud region {m.group(1)}"
    for token in re.split(r"[.\-_]", host):
        if token in _AZURE_REGION:
            return _AZURE_REGION[token], f"hostname names Azure region {token}"
    return None


class IpIndex:
    """Published cloud IP ranges, as a snapshot in data/ip-ranges. An IP outside every range is simply unknown, never guessed."""

    def __init__(self, ranges: list[tuple[ipaddress.IPv4Network, str]], snapshot: str = "") -> None:
        self._ranges = ranges
        self.snapshot = snapshot

    @classmethod
    def load(cls, data_dir: Path) -> "IpIndex":
        path = data_dir / "ip-ranges" / "aws.json"
        if not path.exists():
            return cls([])
        raw = json.loads(path.read_text())
        return cls([(ipaddress.ip_network(p), region) for region, prefixes in raw["regions"].items() for p in prefixes], raw.get("created", ""))

    def lookup(self, ip: str) -> tuple[str, str] | None:
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            return None
        if addr.version != 4:
            return None
        for net, region in self._ranges:
            if addr in net:
                return aws_region(region), f"{ip} is in AWS {region} (ranges of {self.snapshot[:10]})"
        return None


def is_internal(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return a.is_private or a.is_loopback or a.is_link_local
