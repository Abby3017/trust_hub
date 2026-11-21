from typing import Protocol

from gate.models import Facts, Submission


class Analyzer(Protocol):
    """One analysis layer. Real scanners (gitleaks, Semgrep) will implement this too."""

    layer: str

    def applies_to(self, sub: Submission) -> bool: ...

    def analyze(self, sub: Submission) -> Facts: ...
