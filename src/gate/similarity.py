import json
import math
import re
from dataclasses import dataclass
from collections import Counter
from collections.abc import Callable
from urllib.parse import urlparse

from gate.models import SimilarTool, Submission
from gate.store import StoredSubmission


@dataclass(frozen=True)
class Candidate:
    item: StoredSubmission
    score: float

LIKELY_DUPLICATE = 0.6  # tuned by eye on the 5-tool mock catalogue; recalibrate on real tools
RELATED = 0.4
# Shared systems is the weakest signal (many tools read the same ERP), so it weighs least.
# A signal that does not apply is left out and the others are re-weighted.
WEIGHTS = {"purpose": 0.6, "systems": 0.15, "implementation": 0.25}
SHOW_TOP = 3
CANDIDATES = 10  # how many tools the compare agent looks at
CANDIDATE_FLOOR = 0.1  # below this a tool has nothing to do with the new one
_STOP = {"the", "and", "for", "from", "into", "with", "that", "this", "are", "each", "its", "only", "read", "all", "has", "one", "per", "when", "over"}


def _terms(sub: Submission) -> list[str]:
    words = re.findall(r"[a-z]+", f"{sub.manifest.name} {sub.manifest.purpose}".lower())
    return [w[:-1] if w.endswith("s") and len(w) > 3 else w for w in words if len(w) > 2 and w not in _STOP]  # crude plural stem


def _cosine(a: list[str], b: list[str], corpus: list[list[str]]) -> float:
    """TF-IDF cosine over purpose wording. A stand-in for embeddings, which also catch synonyms."""
    idf = {t: math.log((1 + len(corpus)) / (1 + sum(t in doc for doc in corpus))) + 1 for doc in corpus for t in doc}
    va, vb = ({t: n * idf[t] for t, n in Counter(doc).items()} for doc in (a, b))
    dot = sum(va[t] * vb[t] for t in va.keys() & vb.keys())
    norm = math.sqrt(sum(x * x for x in va.values())) * math.sqrt(sum(x * x for x in vb.values()))
    return dot / norm if norm else 0.0


def _jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a | b else 0.0


def _workflow_fingerprint(sub: Submission) -> set[str]:
    """Each node's type, plus host and path for HTTP nodes: the same job calls the same endpoint."""
    prints = set()
    for node in json.loads(sub.artifact)["nodes"]:
        url = node.get("parameters", {}).get("url")
        prints.add(f"{node['type']}|{urlparse(url).hostname}{urlparse(url).path}" if url else node["type"])
    return prints


def _shingles(sub: Submission, n: int = 3) -> set[str]:
    words = re.findall(r"\w+", sub.artifact.lower())
    return {" ".join(words[i : i + n]) for i in range(len(words) - n + 1)}


FINGERPRINTS: dict[str, Callable[[Submission], set[str]]] = {"workflow": _workflow_fingerprint, "code": _shingles, "skill": _shingles}


def _comparable(a: Submission, b: Submission) -> bool:
    return a.manifest.type == b.manifest.type and a.manifest.language == b.manifest.language


class SimilarityFinder:
    """Advisory: which approved tools already do something like this one?"""

    def _scored(self, sub: Submission, catalogue: list[StoredSubmission]) -> list[tuple[StoredSubmission, float, dict[str, float | None]]]:
        others = [(item, Submission(manifest=item.manifest, files=item.files)) for item in catalogue]
        corpus = [_terms(sub)] + [_terms(other) for _, other in others]
        scored = []
        for item, other in others:
            parts: dict[str, float | None] = {
                "purpose": _cosine(corpus[0], _terms(other), corpus),
                "systems": _jaccard(set(sub.manifest.connectors), set(other.manifest.connectors)) if sub.manifest.connectors or other.manifest.connectors else None,
                "implementation": _jaccard(FINGERPRINTS[sub.manifest.type](sub), FINGERPRINTS[other.manifest.type](other)) if _comparable(sub, other) else None,
            }
            weight = {k: WEIGHTS[k] for k, v in parts.items() if v is not None}
            scored.append((item, sum(WEIGHTS[k] * parts[k] for k in weight) / sum(weight.values()), parts))
        return scored

    def find(self, sub: Submission, catalogue: list[StoredSubmission]) -> list[SimilarTool]:
        found = []
        for item, score, parts in self._scored(sub, catalogue):
            if score >= RELATED:
                m = item.manifest
                level = "likely-duplicate" if score >= LIKELY_DUPLICATE else "related"
                found.append(SimilarTool(id=item.id, name=m.name, team=m.team, owner=m.owner, level=level, score=round(score, 2), purpose=round(parts["purpose"], 2), systems=_round(parts["systems"]), implementation=_round(parts["implementation"])))
        return sorted(found, key=lambda s: -s.score)[:SHOW_TOP]

    def candidates(self, sub: Submission, catalogue: list[StoredSubmission], n: int = CANDIDATES) -> list[Candidate]:
        """The n most similar approved tools, even weak matches, for the compare agent to look at closely. Totally unrelated ones are left out."""
        ranked = sorted(((item, round(score, 2)) for item, score, _ in self._scored(sub, catalogue) if score >= CANDIDATE_FLOOR), key=lambda pair: -pair[1])
        return [Candidate(item=item, score=score) for item, score in ranked[:n]]


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 2)
