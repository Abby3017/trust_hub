import hashlib
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from gate import tracing
from gate.ai_review import MockAiReviewer, ReviewResponse, Reviewer
from gate.models import AiFinding, Citation, Facts, Submission
from gate.observability import emit

PROMPT_VERSION = "review-v2"  # bump when the prompt changes: it is part of the cache key and the Langfuse prompt label
PROMPT_NAME = "tool-gate-review"  # the prompt's name in Langfuse
# Same OpenAI model the sibling project picked. Not yet exercised here (no key was available): set GATE_REVIEW_MODEL to change it.
DEFAULT_MODEL = "gpt-6-luna"

SYSTEM_PROMPT = """You review tools that employees built, for a company's internal tool gate.
You get the builder's manifest (what they CLAIM) and the tool's files with line numbers (what it DOES).

Report only differences between the claim and the tool, and risks a pattern scanner cannot see, for example
a secret split across strings, or plain-English instructions that contradict the stated purpose.
Do not give style, quality or general security advice. If nothing is wrong, return an empty list.

Every finding must name the file and the line number, and quote that line exactly, without the line-number prefix.
The line number is the number before the colon, not a list number inside the text: in "7: 2. Keep the name" the line is 7.
The quote is what gets checked: a finding whose quote does not appear in the file is thrown away.

Kinds: purpose_mismatch, undeclared_data_flow, hardcoded_credential, instruction_risk,
automated_decision (the tool makes or sends decisions about people with no human review, but the manifest says it does not),
personal_data (the tool handles personal data, but the manifest says it does not).
Severity: blocker = a credential in the tool, or an undeclared write to a system of record;
high = it does something the manifest says it does not (data sent outside, details kept that were meant to be removed);
medium = a person should take a look; low or info = minor."""


class LlmFinding(BaseModel):
    kind: Literal["purpose_mismatch", "undeclared_data_flow", "hardcoded_credential", "instruction_risk", "automated_decision", "personal_data"]
    severity: Literal["blocker", "high", "medium", "low", "info"]
    claim: str
    actual: str
    file: str
    line: int
    quote: str


class LlmReview(BaseModel):
    findings: list[LlmFinding]


NOT_REVIEWED = {"value"}  # the builder's savings claim is irrelevant to the review: not sent to the model, and not part of the cache key


def build_messages(sub: Submission) -> list[dict[str, str]]:
    """Manifest and tool text only. Company data is never sent."""
    files = "\n\n".join(f"=== {path} ===\n" + "\n".join(f"{n}: {line}" for n, line in enumerate(text.splitlines(), 1)) for path, text in sub.files.items())
    user = f"MANIFEST (the claim):\n{sub.manifest.model_dump_json(indent=2, exclude=NOT_REVIEWED)}\n\nFILES (what the tool does):\n{files}"
    return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": user}]


class OpenAIReviewer:
    layer = "openai-review"

    def __init__(self, model: str, prices: tuple[float, float] | None = None, client: Any = None) -> None:
        self._model = model
        self._prices = prices  # USD per 1M tokens (input, output)
        self._client = client  # created on the first real call, so offline runs never need the package configured

    def review(self, sub: Submission, facts: Facts) -> ReviewResponse:
        if self._client is None:
            import openai

            self._client = openai.OpenAI()
        messages = build_messages(sub)
        with tracing.span("llm:review", as_type="generation", model=self._model, input=messages, metadata={"prompt_version": PROMPT_VERSION}, prompt=tracing.prompt_ref(PROMPT_NAME, PROMPT_VERSION)) as call:
            completion = self._client.chat.completions.parse(model=self._model, messages=messages, response_format=LlmReview)
            message = completion.choices[0].message
            if message.parsed is None:
                raise RuntimeError(f"no usable answer from {self._model}: {message.refusal or completion.choices[0].finish_reason}")
            usage = completion.usage
            tokens_in, tokens_out = (usage.prompt_tokens, usage.completion_tokens) if usage else (0, 0)
            cost = round((tokens_in * self._prices[0] + tokens_out * self._prices[1]) / 1_000_000, 6) if self._prices else None
            findings = [
                AiFinding(kind=f.kind, severity=f.severity, claim=f.claim, actual=f.actual, citation=Citation(location=f"{f.file}:{f.line}", quote=f.quote))
                for f in message.parsed.findings
            ]
            call.update(output=[f.model_dump(mode="json") for f in findings], usage_details={"input": tokens_in, "output": tokens_out}, cost_details={"total": cost} if cost is not None else None)
        return ReviewResponse(findings=findings, layer=self.layer, model=self._model, input_tokens=tokens_in, output_tokens=tokens_out, cost_usd=cost)


class CachedReviewer:
    """Disk cache, then the live reviewer if there is one, then the mock. The cache is what lets the demo replay with no network."""

    def __init__(self, cache_dir: Path, model: str, live: Reviewer | None, fallback: Reviewer) -> None:
        self._dir = cache_dir
        self._model = model
        self._live = live
        self._fallback = fallback

    def _path(self, sub: Submission) -> Path:
        key = hashlib.sha256("\n".join([PROMPT_VERSION, self._model, sub.manifest.model_dump_json(exclude=NOT_REVIEWED), *(f"{p}\n{t}" for p, t in sorted(sub.files.items()))]).encode()).hexdigest()
        return self._dir / f"{key}.json"

    def review(self, sub: Submission, facts: Facts) -> ReviewResponse:
        path = self._path(sub)
        if path.exists():
            with tracing.span("ai-review:cache-hit", metadata={"cache_key": path.stem, "model": self._model, "prompt_version": PROMPT_VERSION}):
                return ReviewResponse.model_validate_json(path.read_text()).model_copy(update={"cache_hit": True, "cost_usd": 0.0})
        if self._live is not None:
            try:
                response = self._live.review(sub, facts)
            except Exception as exc:  # any live failure: say so in the log and fall back, never crash the gate
                emit("ai_review_fallback", tool=sub.manifest.name, error=f"{type(exc).__name__}: {exc}")
                with tracing.span("ai-review:fallback-to-mock", level="WARNING", status_message=f"{type(exc).__name__}: {exc}"):
                    pass
            else:
                self._dir.mkdir(parents=True, exist_ok=True)
                path.write_text(response.model_dump_json(indent=2))
                return response
        return self._fallback.review(sub, facts)


def _prices(env: Mapping[str, str]) -> tuple[float, float] | None:
    try:
        return float(env["GATE_REVIEW_PRICE_IN"]), float(env["GATE_REVIEW_PRICE_OUT"])
    except (KeyError, ValueError):
        return None


def make_reviewer(data_dir: Path, *, offline: bool = False, env: Mapping[str, str] = os.environ, cache_dir: Path | None = None, client: Any = None) -> Reviewer:
    """Cache, then OpenAI when a key is set and --offline is not, then the mock."""
    model = env.get("GATE_REVIEW_MODEL") or DEFAULT_MODEL
    live = OpenAIReviewer(model, _prices(env), client) if env.get("OPENAI_API_KEY") and not offline else None
    mock = MockAiReviewer.from_file(data_dir / "mock_ai_review.json")
    return CachedReviewer(cache_dir or Path(env.get("GATE_CACHE_DIR") or data_dir.parent / "cache"), model, live, mock)


def review_label(env: Mapping[str, str] = os.environ, offline: bool = False) -> str:
    """A short name for the reviewer setup, used to name evaluation runs: model and prompt version, or 'mock'."""
    live = bool(env.get("OPENAI_API_KEY")) and not offline
    return f"{env.get('GATE_REVIEW_MODEL') or DEFAULT_MODEL}-{PROMPT_VERSION}" if live else f"mock-{PROMPT_VERSION}"
