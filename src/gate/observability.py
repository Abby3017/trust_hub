import json
import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("gate")
_submission: ContextVar[str | None] = ContextVar("submission", default=None)


@contextmanager
def bound(submission_id: str) -> Iterator[None]:
    """Every log line written inside this block carries the submission id, so logs can be joined to one submission."""
    token = _submission.set(submission_id)
    try:
        yield
    finally:
        _submission.reset(token)


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "event": record.getMessage(),
            **getattr(record, "ctx", {}),
        }
        return json.dumps(payload)


def configure(log_file: Path) -> None:
    """Send structured JSON log lines to a file, keeping the terminal for results."""
    handler = logging.FileHandler(log_file)
    handler.setFormatter(JsonFormatter())
    log.handlers = [handler]
    log.setLevel(logging.INFO)
    log.propagate = False


def emit(event: str, **ctx: object) -> None:
    if (sid := _submission.get()) and "submission_id" not in ctx:
        ctx = {"submission_id": sid, **ctx}
    log.info(event, extra={"ctx": ctx})
