import json
import logging
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("gate")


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
    log.info(event, extra={"ctx": ctx})
