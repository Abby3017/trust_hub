from gate.models import AiFinding, Citation, Submission


def _norm(text: str) -> str:
    return " ".join(text.split())


def _holds(sub: Submission, citation: Citation) -> bool:
    path, _, line_no = citation.location.rpartition(":")
    lines = sub.files.get(path, "").splitlines()
    if not line_no.isdigit() or not 1 <= int(line_no) <= len(lines):
        return False
    return _norm(citation.quote) in _norm(lines[int(line_no) - 1])


def verify(sub: Submission, findings: list[AiFinding]) -> tuple[list[AiFinding], list[AiFinding]]:
    """Trust control: keep only findings whose quote really sits at the cited file:line."""
    verified = [f for f in findings if _holds(sub, f.citation)]
    return verified, [f for f in findings if f not in verified]
