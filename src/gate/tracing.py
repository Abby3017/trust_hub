"""Thin wrapper over Langfuse, so the rest of the code never imports it.

Tracing is on only when both LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY are set and GATE_TRACING is not "off".
When it is off every helper does nothing. When it is on, a Langfuse failure is logged and the check carries on:
tracing must never block a decision. Our own audit log (SQLite) stays the record of truth; Langfuse is for analysis.
"""
import logging
import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

log = logging.getLogger("gate")
_client_override: Any = None  # tests inject a fake here


def set_client(client: Any) -> None:
    global _client_override
    _client_override = client


def enabled() -> bool:
    return bool(os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY")) and os.environ.get("GATE_TRACING", "on") != "off"


def _client() -> Any:
    if _client_override is not None:
        return _client_override
    from langfuse import get_client

    return get_client()


def _propagate(**attrs: Any) -> Any:
    if _client_override is not None:
        return _client_override.propagate_attributes(**attrs)
    from langfuse import propagate_attributes

    return propagate_attributes(**attrs)


def _warn(what: str, exc: Exception) -> None:
    log.warning("tracing_failed", extra={"ctx": {"what": what, "error": f"{type(exc).__name__}: {exc}"}})


@contextmanager
def _safe(factory) -> Iterator[Any]:
    """Enter a Langfuse context manager. If Langfuse cannot start it, run the body untraced. Never hides an exception from the body."""
    ctx, value = None, None
    try:
        ctx = factory()
        value = ctx.__enter__()
    except Exception as exc:
        _warn("enter", exc)
        ctx = None
    exc_info: tuple = (None, None, None)
    try:
        yield value
    except BaseException as exc:  # only what this body raises: sys.exc_info() would also report an exception the caller is merely handling
        exc_info = (type(exc), exc, exc.__traceback__)
        raise
    finally:
        if ctx is not None:
            try:
                ctx.__exit__(*exc_info)
            except Exception as exc:
                _warn("exit", exc)


class Handle:
    """What a span gives the caller: update it, read its trace id. Does nothing when tracing is off."""

    def __init__(self, observation: Any = None, trace_id: str | None = None, observation_id: str | None = None) -> None:
        self._obs = observation
        self.trace_id = trace_id
        self.observation_id = observation_id  # lets a score attach to this exact step, for example one AI call

    def update(self, **fields: Any) -> None:
        if self._obs is None:
            return
        try:
            self._obs.update(**fields)
        except Exception as exc:
            _warn("update", exc)


_OFF = Handle()


def _trace_id() -> str | None:
    try:
        return _client().get_current_trace_id()
    except Exception:
        return None


def _observation_id() -> str | None:
    try:
        return _client().get_current_observation_id()
    except Exception:
        return None


@contextmanager
def span(name: str, as_type: str = "span", **fields: Any) -> Iterator[Handle]:
    """A step inside the current trace. as_type='generation' for an LLM call (model, input, usage_details, cost_details)."""
    if not enabled():
        yield _OFF
        return
    with _safe(lambda: _client().start_as_current_observation(name=name, as_type=as_type, **fields)) as obs:
        yield Handle(obs, _trace_id(), _observation_id()) if obs is not None else _OFF


@contextmanager
def trace(name: str, session_id: str, tags: list[str], metadata: dict[str, str], user_id: str | None = None) -> Iterator[Handle]:
    """The root of one submission's trace. Everything started inside it joins the same trace."""
    if not enabled():
        yield _OFF
        return
    with _safe(lambda: _propagate(trace_name=name, session_id=session_id, tags=tags, metadata=metadata, user_id=user_id)):
        with span(name, metadata=metadata) as root:
            yield root


def score(trace_id: str | None, name: str, value: float | str, data_type: str = "CATEGORICAL", comment: str | None = None, observation_id: str | None = None) -> None:
    """Attach a score or note to an existing trace, or to one step of it when observation_id is given."""
    if not trace_id or not enabled():
        return
    try:
        extra = {"observation_id": observation_id} if observation_id else {}
        _client().create_score(trace_id=trace_id, name=name, value=value, data_type=data_type, comment=comment, **extra)
    except Exception as exc:
        _warn("score", exc)


def flush() -> None:
    if not enabled():
        return
    try:
        _client().flush()
    except Exception as exc:
        _warn("flush", exc)


_prompt_cache: dict[tuple[str, str], Any] = {}


def prompt_ref(name: str, label: str) -> Any:
    """The Langfuse prompt (name, label) if it was synced, so a generation links to the exact prompt version. None otherwise."""
    if not enabled():
        return None
    if (name, label) not in _prompt_cache:
        try:
            _prompt_cache[(name, label)] = _client().get_prompt(name, label=label)
        except Exception:  # not synced yet: the generation still carries prompt_version in its metadata
            _prompt_cache[(name, label)] = None
    return _prompt_cache[(name, label)]


def sync_prompt(name: str, text: str, label: str, commit_message: str = "") -> str:
    """Push the prompt to Langfuse as a new version, labelled with our PROMPT_VERSION. Does nothing if the text is unchanged."""
    if not enabled():
        return "tracing is off: set LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY"
    try:
        client = _client()
        try:
            current = client.get_prompt(name, label=label)
            if current.prompt == text:
                return f"unchanged: {name} version {current.version} already has this text (label {label})"
        except Exception:
            pass  # no prompt with that label yet
        created = client.create_prompt(name=name, prompt=text, labels=[label], type="text", commit_message=commit_message or f"prompt {label}")
        _prompt_cache.pop((name, label), None)
        return f"created: {name} version {created.version}, label {label}"
    except Exception as exc:
        _warn("sync_prompt", exc)
        return f"failed: {type(exc).__name__}: {exc}"


def run_dataset_experiment(dataset: str, items: list[dict], run_name: str, task, evaluators: list, run_evaluators: list, metadata: dict[str, str]) -> str | None:
    """One named run over a dataset, so runs can be compared side by side in Langfuse. Returns the run's URL, or None if it could not be recorded."""
    if not enabled():
        return None
    try:
        client = _client()
        client.create_dataset(name=dataset, description="Expected answers for the gate's sample tools (data/labels.json)")
        for item in items:
            client.create_dataset_item(dataset_name=dataset, **item)
        result = client.get_dataset(dataset).run_experiment(name=dataset, run_name=run_name, task=task, evaluators=evaluators, run_evaluators=run_evaluators, max_concurrency=1, metadata=metadata)
        client.flush()
        return getattr(result, "dataset_run_url", None)
    except Exception as exc:
        _warn("run_dataset_experiment", exc)
        return None


def trace_url(trace_id: str | None) -> str | None:
    """A link that opens this trace in Langfuse, or None when tracing is off."""
    if not trace_id or not enabled():
        return None
    try:
        return _client().get_trace_url(trace_id=trace_id)
    except Exception:
        return None
