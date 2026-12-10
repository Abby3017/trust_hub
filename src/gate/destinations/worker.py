"""The only code that touches the network, run as a separate, locked-down process (see inspect.py).

It reads a JSON list of host names on stdin, asks DNS for each one, and prints the addresses. It never opens a connection to those hosts, never reads a file,
and imports nothing from the gate. Standard library only, so the parent can start it with `python -I` and an empty environment."""

import json
import re
import socket
import sys

_HOST = re.compile(r"^(?=.{1,253}$)[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$")
MAX_HOSTS = 20
MAX_IPS = 8


def _limit() -> None:
    try:
        import resource

        resource.setrlimit(resource.RLIMIT_CPU, (5, 5))  # a runaway loop is killed by the kernel
        resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))  # cannot write files
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except Exception:  # no `resource` module (Windows) or a refused limit: the parent's timeout and empty environment still apply
        pass


def main() -> int:
    _limit()
    try:
        hosts = json.loads(sys.stdin.read(65536))["hosts"][:MAX_HOSTS]
    except Exception:
        print(json.dumps({"error": "bad request"}))
        return 2
    out: dict[str, dict] = {}
    for host in hosts:
        if not isinstance(host, str) or not _HOST.match(host):
            out[str(host)[:80]] = {"ips": [], "error": "not a valid host name"}
            continue
        try:
            infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)  # name lookup only; no connect
            out[host] = {"ips": sorted({i[4][0] for i in infos})[:MAX_IPS], "error": None}
        except Exception as exc:
            out[host] = {"ips": [], "error": type(exc).__name__}
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
