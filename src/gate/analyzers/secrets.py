import re

from gate.models import Facts, Ref, Submission

_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"(?i)Bearer\s+[A-Za-z0-9._-]{20,}"),
    re.compile(r"""(?i)(?:api[_-]?key|secret|token|password)["']?\s*[:=]\s*["'][^"']{12,}["']"""),
]


class MockSecretScanner:
    """Stand-in for gitleaks: regex over every file. The secret itself is never stored."""

    layer = "mock-gitleaks"

    def applies_to(self, sub: Submission) -> bool:
        return True

    def analyze(self, sub: Submission) -> Facts:
        found = [
            Ref(value="hard-coded secret", location=f"{path}:{n}", layer=self.layer)
            for path, text in sub.files.items()
            for n, line in enumerate(text.splitlines(), 1)
            if any(p.search(line) for p in _PATTERNS)
        ]
        return Facts(secrets=found)
