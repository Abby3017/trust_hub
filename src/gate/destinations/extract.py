"""Find the hosts and databases a tool talks to by reading its text. Nothing is run, and no credential is kept.

A connection string such as postgresql://user:password@db.example.com:5432/app has a password in it. Only the host is captured; the user and password
never leave this function (the secret scanner already flags a hard-coded one as its own finding)."""

import re

from gate.models import Destination, Submission

_ADDRESS = re.compile(
    r"""(?P<scheme>https?|wss?|jdbc:[a-z0-9]+|postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|rediss?|mssql|sqlserver|amqps?|clickhouse)://   # a web address or a database URL
        (?:[^\s/@"'<>]*@)?                                                                                                               # optional user:password@ (skipped, never captured)
        (?P<host>[A-Za-z0-9][A-Za-z0-9.-]*[A-Za-z0-9])""",
    re.I | re.X,
)
_WEB = {"http", "https", "ws", "wss"}
MAX_DESTINATIONS = 20


def extract(sub: Submission) -> list[Destination]:
    """Every distinct (host, kind) with the first place it is written. Capped so a huge file cannot flood the resolver."""
    seen: dict[tuple[str, str], Destination] = {}
    for path, text in sorted(sub.files.items()):
        for n, line in enumerate(text.splitlines(), 1):
            for m in _ADDRESS.finditer(line):
                host = m.group("host").lower().rstrip(".")
                kind = "api" if m.group("scheme").lower() in _WEB else "db"
                seen.setdefault((host, kind), Destination(host=host, kind=kind, location=f"{path}:{n}"))
    return list(seen.values())[:MAX_DESTINATIONS]
