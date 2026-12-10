"""Cut a tool into windows of lines for the tagging agent. Line numbers stay absolute so a quote can be checked against the real file."""

from dataclasses import dataclass

from gate.models import Submission

CHUNK_LINES = 60
OVERLAP = 5  # so a statement that straddles a boundary is seen whole in one chunk
MAX_CHUNKS = 12  # a huge tool is partly tagged, and says so (coverage), rather than costing without limit


@dataclass(frozen=True)
class Chunk:
    file: str
    first: int  # 1-based, inclusive
    last: int
    text: str  # the lines, each prefixed with its absolute line number


def chunks(sub: Submission) -> tuple[list[Chunk], int]:
    """(chunks to tag, total chunks the tool has). The two differ when the cap cut the tool short."""
    out: list[Chunk] = []
    for path, text in sorted(sub.files.items()):
        lines = text.splitlines()
        start = 0
        while start < len(lines):
            end = min(start + CHUNK_LINES, len(lines))
            out.append(Chunk(path, start + 1, end, "\n".join(f"{n}: {lines[n - 1]}" for n in range(start + 1, end + 1))))
            if end == len(lines):
                break
            start = end - OVERLAP
    return out[:MAX_CHUNKS], len(out)
