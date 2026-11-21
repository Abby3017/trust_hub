import re

from gate.analyzers.calls import facts_for_call
from gate.models import Facts, Ref, Submission
from gate.policy import Policy

_URL = re.compile(r"https?://([A-Za-z0-9.-]+)")
_EMAIL = re.compile(r"[\w.+-]+@([A-Za-z0-9.-]+\.[A-Za-z]{2,})")


class SkillScanner:
    """Regex over SKILL.md for outside destinations. Meaning-level risks are left to the AI review later."""

    layer = "skill-regex"

    def __init__(self, policy: Policy) -> None:
        self._policy = policy

    def applies_to(self, sub: Submission) -> bool:
        return sub.manifest.type == "skill"

    def analyze(self, sub: Submission) -> Facts:
        parts: list[Facts] = []
        for n, line in enumerate(sub.artifact.splitlines(), 1):
            loc = f"{sub.manifest.artifact_file}:{n}"
            for url in _URL.finditer(line):
                parts.append(facts_for_call(self._policy, url.group(1), "GET", loc, self.layer))
            for email in _EMAIL.finditer(line):
                parts.append(Facts(egress=[Ref(value=email.group(1), location=loc, layer=self.layer)]))
        return Facts.merge(parts)
