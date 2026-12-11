"""Two facts read from the code by plain text matching, never by a model and never by running it:
does the tool call an AI model, and does it query a table that holds personal data. Both only ever add obligations.

Limits: a model reached through a company wrapper library is not seen, nor is a table reached through an ORM or a name built at run time."""

import re
from pathlib import Path

import yaml

from gate.models import Ref, Submission

LAYER = "data-use"
CODE = (".py", ".ts", ".js", ".json", ".sql")
# shortcut: a column is a name, a call, a CASE or "x AS y". An implicit alias ("name n") is missed, which keeps English sentences out; parse the SQL if that matters.
_ITEM = r"""(?:CASE\b[^;]{0,300}?\bEND|\w+\((?:[^()]|\([^()]*\))*\)|[\w.*`\[\]]+)(?:\s+AS\s+\w+)?"""
_SELECT = re.compile(rf"""\bSELECT\s+(?:(?:DISTINCT|TOP\s+\d+)\s+)?{_ITEM}(?:[\s"'+\\]*,[\s"'+\\]*{_ITEM})*[\s"'+\\]+(?=FROM\b)""", re.I)
_MODEL_CALL = [
    re.compile(p, re.I)
    for p in (
        r"^\s*(?:from\s+|import\s+(?:[\w.]+(?:\s+as\s+\w+)?\s*,\s*)*)(?:openai|anthropic|mistralai|cohere|ollama|litellm|langchain\w*|llama_index|transformers|vertexai|google\.generativeai|google\.genai)\b",
        r"^\s*from\s+google\s+import\s+genai\b",
        r"""(?:\bfrom\s+|\brequire\(\s*|\bimport\(\s*)["'](?:openai|@anthropic-ai/sdk|@google/generative-ai|@google/genai|@mistralai/mistralai|cohere-ai|ollama|ai|@ai-sdk/[\w-]+|langchain|@langchain/[\w-]+)(?:/[^"']*)?["']""",
        r"api\.openai\.com|openai\.azure\.com|api\.anthropic\.com|generativelanguage\.googleapis\.com|api\.mistral\.ai|api\.cohere\.|bedrock-runtime",
        r"""["'](?:type|node)["']\s*:\s*["'][^"']*(?:llm|openai|anthropic)[^"']*["']""",
    )
]


def load_tables(data_dir: Path) -> dict[str, str]:
    path = data_dir / "data-tables.yaml"
    return yaml.safe_load(path.read_text())["tables"] if path.exists() else {}


def _code_files(sub: Submission):
    return ((path, text) for path, text in sorted(sub.files.items()) if path.endswith(CODE))


def model_calls(sub: Submission) -> list[Ref]:
    """The first line in each file that shows a call to a model."""
    out = []
    for path, text in _code_files(sub):
        for n, line in enumerate(text.splitlines(), 1):
            if any(p.search(line) for p in _MODEL_CALL):
                out.append(Ref(value=line.strip()[:120], location=f"{path}:{n}", layer=LAYER))
                break
    return out


def personal_tables(sub: Submission, tables: dict[str, str]) -> list[Ref]:
    """Listed tables the code queries or writes, one entry per table. A name counts only next to SQL, so a variable or a comment called "customers" does not."""
    if not tables:
        return []
    name = r"""\s+(?:[\w`"\[\]]+\.)?[`"\[]?(""" + "|".join(map(re.escape, tables)) + r""")\b"""
    read = re.compile(r"\b(?:FROM|JOIN)" + name, re.I)
    write = re.compile(r"\b(?:INSERT\s+INTO|DELETE\s+FROM|UPDATE(?=\s+\S+\s+SET\b))" + name, re.I)
    found: dict[str, Ref] = {}
    for path, text in _code_files(sub):
        text = re.sub(r"(?m)^[ \t]*from[ \t]+[\w.]+[ \t]+import\b.*$", "", text)  # a Python import is not a query
        selects = [s.end() for s in _SELECT.finditer(text)]
        reads = [m for m in read.finditer(text) if any(0 <= m.start() - end <= 400 for end in selects)]
        for m in sorted([*reads, *write.finditer(text)], key=lambda m: m.start()):
            table = m.group(1).lower()
            found.setdefault(table, Ref(value=f"{table} ({tables[table]})", location=f"{path}:{text.count(chr(10), 0, m.start()) + 1}", layer=LAYER))
    return list(found.values())
