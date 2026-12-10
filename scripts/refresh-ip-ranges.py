#!/usr/bin/env python3
"""Rebuild data/ip-ranges/aws.json from AWS's published ip-ranges.json (public, no account needed).

Keeps only the IPv4 EC2 prefixes (RDS and most customer-hosted services run inside them) grouped by region, so the file stays small.
Usage: scripts/refresh-ip-ranges.py [path-or-url]   (default: https://ip-ranges.amazonaws.com/ip-ranges.json)
"""
import json
import sys
import urllib.request
from pathlib import Path

SOURCE = sys.argv[1] if len(sys.argv) > 1 else "https://ip-ranges.amazonaws.com/ip-ranges.json"
OUT = Path(__file__).resolve().parent.parent / "data" / "ip-ranges" / "aws.json"

raw = json.load(urllib.request.urlopen(SOURCE, timeout=60)) if SOURCE.startswith("http") else json.loads(Path(SOURCE).read_text())
regions: dict[str, set[str]] = {}
for p in raw["prefixes"]:
    if p["service"] == "EC2":
        regions.setdefault(p["region"], set()).add(p["ip_prefix"])
OUT.write_text(json.dumps({"source": "https://ip-ranges.amazonaws.com/ip-ranges.json", "created": raw["createDate"], "service": "EC2 IPv4", "regions": {r: sorted(v) for r, v in sorted(regions.items())}}, separators=(",", ":")))
print(f"{OUT}: {sum(len(v) for v in regions.values())} prefixes in {len(regions)} regions, snapshot {raw['createDate']}")
