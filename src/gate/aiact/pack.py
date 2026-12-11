import re
from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass(frozen=True)
class Pack:
    version: str
    status: str
    article_5: dict[str, dict]
    annex_iii: dict[str, dict]
    conditions: dict[str, dict]
    profiling_override: dict
    article_6_1: dict
    domain_terms: dict[str, list[str]]

    @classmethod
    def load(cls, data_dir: Path) -> "Pack":
        raw = yaml.safe_load((data_dir / "ai-act-pack" / "ai-act.yaml").read_text())
        terms = yaml.safe_load((data_dir / "ai-act-pack" / "domain_terms.yaml").read_text())["areas"]
        return cls(
            version=raw["version"], status=raw["status"],
            article_5={p["id"]: p for p in raw["article_5"]}, annex_iii={p["id"]: p for p in raw["annex_iii"]},
            conditions={c["id"]: c for c in raw["article_6_3"]["conditions"]}, profiling_override=raw["article_6_3"]["profiling_override"], article_6_1=raw["article_6_1"], domain_terms=terms,
        )

    def domain_hits(self, text: str) -> list[str]:
        """Annex III area words found in the text, as 'word (area)'. Whole words only, case ignored."""
        found = []
        for area, words in self.domain_terms.items():
            for w in words:
                if re.search(rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])", text, re.I):
                    found.append(f"{w} ({area})")
        return found
