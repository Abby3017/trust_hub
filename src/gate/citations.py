from gate.analyzers.secrets import redact
from gate.models import AiFinding, Citation, Submission


def _norm(text: str) -> str:
    return " ".join(redact(text).split())  # a model only ever saw the redacted line


def _locate(sub: Submission, citation: Citation) -> str | None:
    """Where the quote really is, as file:line, or None if the tool does not contain it.
    Models often get the line number wrong while quoting correctly, so the quote is what is checked and code works out the line:
    the cited file first, the cited line if it matches, otherwise the nearest line that does."""
    path, _, line_no = citation.location.rpartition(":")
    claimed = int(line_no) if line_no.isdigit() else None
    quote = _norm(citation.quote)
    if not quote:
        return None
    for name in [path, *sub.files]:
        hits = [n for n, line in enumerate(sub.files.get(name, "").splitlines(), 1) if quote in _norm(line)]
        if hits:
            return f"{name}:{min(hits, key=lambda n: abs(n - claimed)) if claimed is not None else hits[0]}"
    return None


def locate(sub: Submission, citation: Citation) -> str | None:
    """Public form of _locate: where the quote really is, as file:line, or None if the tool does not contain it."""
    return _locate(sub, citation)


def verify(sub: Submission, findings: list[AiFinding]) -> tuple[list[AiFinding], list[AiFinding]]:
    """Trust control: keep only findings whose quote really appears in the tool. The location is set from the tool, not from the model;
    when it differs from what the model said, the model's version is kept in reported_location."""
    verified, dropped = [], []
    for f in findings:
        where = _locate(sub, f.citation)
        if where is None:
            dropped.append(f)
        elif where == f.citation.location:
            verified.append(f)
        else:
            verified.append(f.model_copy(update={"citation": f.citation.model_copy(update={"location": where, "reported_location": f.citation.location})}))
    return verified, dropped
