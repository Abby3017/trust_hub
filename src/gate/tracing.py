"""Thin wrapper over Langfuse, so the rest of the code never imports it.

Tracing is on only when both LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY are set and GATE_TRACING is not "off".
When it is off every helper does nothing. When it is on, a Langfuse failure is logged and the check carries on:
tracing must never block a decision. Our own audit log (SQLite) stays the record of truth; Langfuse is for analysis.
"""
import logging
import os
import sys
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
    try:
        yield value
    finally:
        if ctx is not None:
            try:
                ctx.__exit__(*sys.exc_info())
            except Exception as exc:
                _warn("exit", exc)


class Handle:
    """What a span gives the caller: update it, read its trace id. Does nothing when tracing is off."""

    def __init__(self, observation: Any = None, trace_id: str | None = None) -> None:
        self._obs = observation
        self.trace_id = trace_id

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


@contextmanager
def span(name: str, as_type: str = "span", **fields: Any) -> Iterator[Handle]:
    """A step inside the current trace. as_type='generation' for an LLM call (model, input, usage_details, cost_details)."""
    if not enabled():
        yield _OFF
        return
    with _safe(lambda: _client().start_as_current_observation(name=name, as_type=as_type, **fields)) as obs:
        yield Handle(obs, _trace_id()) if obs is not None else _OFF


@contextmanager
def trace(name: str, session_id: str, tags: list[str], metadata: dict[str, str]) -> Iterator[Handle]:
    """The root of one submission's trace. Everything started inside it joins the same trace."""
    if not enabled():
        yield _OFF
        return
    with _safe(lambda: _propagate(trace_name=name, session_id=session_id, tags=tags, metadata=metadata)):
        with span(name, metadata=metadata) as root:
            yield root


def score(trace_id: str | None, name: str, value: float | str, data_type: str = "CATEGORICAL", comment: str | None = None) -> None:
    """Attach a score or note to an existing trace, for example the reviewer's decision."""
    if not trace_id or not enabled():
        return
    try:
        _client().create_score(trace_id=trace_id, name=name, value=value, data_type=data_type, comment=comment)
    except Exception as exc:
        _warn("score", exc)


def flush() -> None:
    if not enabled():
        return
    try:
        _client().flush()
    except Exception as exc:
        _warn("flush", exc)
