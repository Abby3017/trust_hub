from dataclasses import dataclass
from pathlib import Path

import yaml


@dataclass(frozen=True)
class TagSpec:
    id: str
    description: str
    attribute: str = ""  # empty: the tag takes no attribute


def load_vocabulary(data_dir: Path) -> dict[str, TagSpec]:
    raw = yaml.safe_load((data_dir / "tags" / "vocabulary.yaml").read_text())
    return {t["id"]: TagSpec(t["id"], t["description"], t.get("attribute", "")) for t in raw["tags"]}
