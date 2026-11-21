import json
import sqlite3
from datetime import datetime, timezone

from gate.observability import emit


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class AuditLog:
    """Append-only record of what happened to each submission. Feeds the kill metrics."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def record(self, submission_id: str, event: str, payload: dict) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO events (ts, submission_id, event, payload) VALUES (?, ?, ?, ?)",
                (now(), submission_id, event, json.dumps(payload)),
            )
        emit(event, submission_id=submission_id, **payload)

    def events(self, submission_id: str | None = None) -> list[dict]:
        query = "SELECT ts, submission_id, event, payload FROM events"
        args: tuple = ()
        if submission_id:
            query += " WHERE submission_id = ?"
            args = (submission_id,)
        rows = self._conn.execute(query + " ORDER BY id", args).fetchall()
        return [{**dict(r), "payload": json.loads(r["payload"])} for r in rows]
