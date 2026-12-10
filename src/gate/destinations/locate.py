"""Turn the hosts a tool names into regions.

Order, cheapest and most certain first: company connectors and allowlisted hosts (governed by policy, not by this check), the demo map for the fake
example hosts, a region written in the hostname, and only then DNS plus the published cloud IP ranges. DNS runs in a locked-down child process
(worker.py) and only when `live_dns` is on; offline mode never asks DNS anything."""

import json
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

from gate.destinations import geo
from gate.destinations.extract import extract
from gate.models import Destination, Submission
from gate.policy import Policy

WORKER = Path(__file__).with_name("worker.py")
RESERVED = (".example", ".test", ".invalid", ".localhost")  # names that can never exist in DNS
Resolver = Callable[[list[str]], dict[str, dict]]


def resolve_in_subprocess(hosts: list[str], timeout: float = 10.0) -> dict[str, dict]:
    """Ask DNS for each host in a separate Python process: isolated mode, empty environment (no keys or tokens), an empty working directory,
    its own session, CPU and file limits, and a hard timeout. It runs fixed code of ours on validated host names; the tool's own code is never executed.
    This is not a sandbox for hostile code, and DNS still tells the resolver which names were asked."""
    if not hosts:
        return {}
    try:
        done = subprocess.run(
            [sys.executable, "-I", str(WORKER)], input=json.dumps({"hosts": hosts}), capture_output=True, text=True, timeout=timeout,
            env={}, cwd=tempfile.gettempdir(), close_fds=True, start_new_session=True,
        )
        data = json.loads(done.stdout)
        if isinstance(data, dict) and "error" not in data:
            return data
        error = "resolver refused the request"
    except subprocess.TimeoutExpired:
        error = "timed out"
    except Exception as exc:
        error = f"resolver failed: {type(exc).__name__}"
    return {h: {"ips": [], "error": error} for h in hosts}


class DestinationInspector:
    def __init__(self, policy: Policy, demo_hosts: dict[str, dict], ip_index: geo.IpIndex, *, live_dns: bool = False, resolver: Resolver = resolve_in_subprocess) -> None:
        self._approved = {c.host for c in policy.connectors} | set(policy.egress_allowlist)
        self._demo = demo_hosts
        self._ips = ip_index
        self._live = live_dns
        self._resolver = resolver

    @classmethod
    def from_data(cls, policy: Policy, data_dir: Path, *, live_dns: bool = False, resolver: Resolver = resolve_in_subprocess) -> "DestinationInspector":
        demo = json.loads((data_dir / "hosts.json").read_text())["hosts"] if (data_dir / "hosts.json").exists() else {}
        return cls(policy, demo, geo.IpIndex.load(data_dir), live_dns=live_dns, resolver=resolver)

    def inspect(self, sub: Submission) -> list[Destination]:
        found = extract(sub)
        located: dict[str, Destination] = {}
        to_resolve: list[Destination] = []
        for d in found:
            if d.host in self._approved:
                located[d.host] = d.model_copy(update={"region": "approved", "how": "company connector or allowlisted host: governed by policy"})
            elif d.host in self._demo:
                entry = self._demo[d.host]
                located[d.host] = d.model_copy(update={"region": entry["region"], "how": f"demo map: {entry.get('note', 'sample data')}"})
            elif found_hint := geo.hint(d.host):
                located[d.host] = d.model_copy(update={"region": found_hint[0], "how": found_hint[1]})
            elif d.host.endswith(RESERVED) or d.host in {"localhost"}:
                located[d.host] = d.model_copy(update={"region": "internal" if d.host == "localhost" else None, "how": "reserved name: it does not exist in DNS, so no region can be found"})
            elif geo.is_internal(d.host):
                located[d.host] = d.model_copy(update={"region": "internal", "how": "private address"})
            else:
                to_resolve.append(d)
        if to_resolve and self._live:
            answers = self._resolver(sorted({d.host for d in to_resolve}))
            for d in to_resolve:
                located.setdefault(d.host, self._from_dns(d, answers.get(d.host, {"ips": [], "error": "no answer"})))
        for d in to_resolve:
            located.setdefault(d.host, d.model_copy(update={"region": None, "how": "not resolved: offline mode asks no DNS and the name has no region hint"}))
        # keep one entry per place it is written, in the order found
        return [located[d.host].model_copy(update={"location": d.location, "kind": d.kind}) for d in found]

    def _from_dns(self, d: Destination, answer: dict) -> Destination:
        ips = answer.get("ips", [])
        if not ips:
            return d.model_copy(update={"region": None, "how": f"DNS lookup failed ({answer.get('error')})"})
        if all(geo.is_internal(ip) for ip in ips):
            return d.model_copy(update={"region": "internal", "how": "resolves to a private address", "ips": ips})
        for ip in ips:
            if hit := self._ips.lookup(ip):
                return d.model_copy(update={"region": hit[0], "how": hit[1], "ips": ips})
        return d.model_copy(update={"region": None, "how": f"resolves to {ips[0]}, which is not in the bundled cloud ranges (a CDN or another provider)", "ips": ips})
