import re

from gate.analyzers.calls import facts_for_call
from gate.models import Facts, Ref, Submission
from gate.policy import Policy

_CALL = re.compile(r"\b(?:requests|httpx|axios)\.(get|post|put|patch|delete)\(|\bfetch\(", re.I)
_URL = re.compile(r"https?://([A-Za-z0-9.-]+)")
_METHOD = re.compile(r"""method\s*[:=]\s*["'](\w+)["']""", re.I)
_SQL_WRITE = re.compile(r"\b(?:INSERT\s+INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM)\b", re.I)
_CODE_FILES = (".py", ".ts", ".js")
_RISKY = re.compile(r"\bsubprocess\.|\bos\.system\(|\bchild_process\b|\beval\(")


class MockCodeScanner:
    """Stand-in for Semgrep on Python and TypeScript. Line-by-line; URL must be a literal on the call line."""

    layer = "mock-semgrep"

    def __init__(self, policy: Policy) -> None:
        self._policy = policy

    def applies_to(self, sub: Submission) -> bool:
        return any(path.endswith(_CODE_FILES) for path in sub.files)

    def analyze(self, sub: Submission) -> Facts:
        parts: list[Facts] = []
        lines = ((f"{path}:{n}", line) for path, text in sorted(sub.files.items()) if path.endswith(_CODE_FILES) for n, line in enumerate(text.splitlines(), 1))
        for loc, line in lines:
            if (call := _CALL.search(line)) and (url := _URL.search(line)):
                method = call.group(1) or (m.group(1) if (m := _METHOD.search(line)) else "GET")
                parts.append(facts_for_call(self._policy, url.group(1), method, loc, self.layer))
            if _SQL_WRITE.search(line):
                parts.append(Facts(writes=[Ref(value="sql-write", location=loc, layer=self.layer)]))
            if _RISKY.search(line):
                parts.append(Facts(risky_calls=[Ref(value="shell/eval", location=loc, layer=self.layer)]))
        return Facts.merge(parts)
