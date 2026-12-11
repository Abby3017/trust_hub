#!/usr/bin/env python3
"""Build data/ai-act-pack/ai-act.yaml from the official text of Regulation (EU) 2024/1689.

The text comes from the Publications Office (the publisher of EUR-Lex), never from memory or a summary. Run it again when the law or its guidance changes,
bump the version, and re-run the eval set (`gate aiact eval`). Usage: scripts/build-ai-act-pack.py [--html saved.xhtml]"""

import argparse
import re
import sys
import urllib.request
from datetime import date
from html.parser import HTMLParser
from pathlib import Path

import yaml

CELEX = "32024R1689"
URL = f"http://publications.europa.eu/resource/celex/{CELEX}"
OUT = Path(__file__).resolve().parent.parent / "data" / "ai-act-pack" / "ai-act.yaml"


class Lines(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.lines: list[str] = []

    def handle_data(self, data: str) -> None:
        text = re.sub(r"\s+", " ", data.replace("\xa0", " ")).strip()
        if text:
            self.lines.append(text)


def fetch() -> bytes:
    req = urllib.request.Request(URL, headers={"Accept": "application/xhtml+xml", "Accept-Language": "eng"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def section(lines: list[str], start: str, end: str) -> list[str]:
    i = lines.index(start)
    return lines[i : lines.index(end, i + 1)]


def _body(lines: list[str], i: int, stop) -> str:
    """The text that follows a marker line, up to the next marker, joined with spaces (keeps sub-points and trailing sentences)."""
    out = []
    for x in lines[i + 1 :]:
        if stop(x):
            break
        out.append(x)
    return " ".join(out)


def lettered(lines: list[str], last: str = "z") -> list[tuple[str, str]]:
    """'(a)' on one line, its text on the following lines. Letters must run a, b, c, ... so the roman sub-points (i), (ii) are not mistaken for letters."""
    out, want = [], "a"
    for i in range(len(lines) - 1):
        if lines[i] == f"({want})" and want <= last:
            nxt = None if want == last else f"({chr(ord(want) + 1)})"  # the last letter has sub-points (i), (ii) that belong to it
            out.append((want, _body(lines, i, lambda x: x == nxt or re.match(r"\d\. ", x) is not None or x.startswith("Notwithstanding the first subparagraph"))))
            want = chr(ord(want) + 1)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--html", type=Path, help="a saved copy of the official XHTML instead of downloading it")
    args = ap.parse_args()
    parser = Lines()
    parser.feed((args.html.read_bytes() if args.html else fetch()).decode("utf-8"))
    L = parser.lines

    art5 = section(L, "Article 5", "Article 6")
    first = next(i for i, x in enumerate(art5) if x.startswith("1. The following AI practices"))
    end = next(i for i, x in enumerate(art5) if x.startswith("2. The use of"))
    prohibited = []
    for letter, text in [(a, b) for a, b in lettered(art5[first:end], last="h")]:
        prohibited.append({"id": f"5(1)({letter})", "ref": f"Article 5(1), point ({letter})", "text": text})

    art6 = section(L, "Article 6", "Article 7")
    p3 = next(i for i, x in enumerate(art6) if x.startswith("3. By derogation"))
    p4 = next(i for i, x in enumerate(art6) if x.startswith("4. A provider"))
    conditions = [{"id": a, "ref": f"Article 6(3), first subparagraph, point ({a})", "text": t} for a, t in lettered(art6[p3:p4], last="d")]
    override = next(x for x in art6 if x.startswith("Notwithstanding the first subparagraph"))
    derogation = art6[p3][3:].strip()
    p1 = next(x for x in art6 if x.startswith("1. Irrespective"))

    annex = section(L, "ANNEX III", "ANNEX IV")
    points, area, area_no = [], "", 0
    i = 0
    while i < len(annex):
        m = re.fullmatch(r"([1-8])\.", annex[i])
        if m:
            area_no, area = int(m.group(1)), annex[i + 1].rstrip(":")
            if not re.fullmatch(r"\([a-z]\)", annex[i + 2]):  # the area has no lettered points: its own sentence is the text (after the "Title:" part)
                points.append({"id": f"{area_no}", "area": area.split(":")[0], "ref": f"Annex III, point {area_no}", "text": annex[i + 1]})
            area = area.split(":")[0]
            i += 2
            continue
        if re.fullmatch(r"\([a-z]\)", annex[i]) and area_no:
            points.append({"id": f"{area_no}({annex[i][1]})", "area": area, "ref": f"Annex III, point {area_no}({annex[i][1]})", "text": _body(annex, i, lambda x: re.fullmatch(r"\([a-z]\)|[1-8]\.", x) is not None)})
            i += 2
            continue
        i += 1

    pack = {
        "name": "EU AI Act: high-risk classification (Article 5, Article 6(2), Annex III)",
        "version": date.today().isoformat(),
        "status": "draft",  # becomes approved only after a lawyer has reviewed this file
        "source": {"regulation": "Regulation (EU) 2024/1689", "celex": CELEX, "url": f"https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:{CELEX}", "text_from": URL, "retrieved": date.today().isoformat()},
        "note": "Texts are copied from the official Official Journal version. The high-risk timelines were under review through the EU's Digital Omnibus proposal; the pack is versioned so a change in the law is a new version and a re-run of the eval set.",
        "article_5": prohibited,
        "article_6_1": {"ref": "Article 6(1)", "text": p1, "handled": "out of scope: always goes to a person"},
        "article_6_3": {"ref": "Article 6(3)", "derogation": derogation, "conditions": conditions, "profiling_override": {"ref": "Article 6(3), last subparagraph", "text": override}},
        "annex_iii": points,
    }
    expected = {"article_5": 8, "conditions": 4}
    if len(prohibited) != expected["article_5"] or len(conditions) != expected["conditions"] or len(points) != 25:
        sys.exit(f"unexpected structure: {len(prohibited)} prohibitions, {len(conditions)} conditions, {len(points)} Annex III points (expected 8, 4, 25)")
    OUT.write_text(yaml.safe_dump(pack, sort_keys=False, allow_unicode=True, width=10_000))
    print(f"wrote {OUT.relative_to(OUT.parent.parent.parent)}: {len(prohibited)} prohibitions, {len(points)} Annex III points, {len(conditions)} Article 6(3) conditions")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
