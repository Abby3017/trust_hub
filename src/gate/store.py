import json
import sqlite3
from typing import Literal

from pydantic import BaseModel

from gate.audit import now
from gate.errors import ReviewError
from gate.models import Decision, Manifest

Status = Literal["pending", "approved", "rejected"]


class StoredSubmission(BaseModel):
    id: str
    manifest: Manifest
    decision: Decision
    status: Status
    created_at: str
    files: dict[str, str]  # the tool itself, kept so later submissions can be compared with it


class SubmissionStore:
    """Submissions and the catalogue (the approved ones)."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def add(self, sid: str, manifest: Manifest, decision: Decision, files: dict[str, str]) -> None:
        with self._conn:
            self._conn.execute("INSERT INTO artifacts (submission_id, files) VALUES (?, ?)", (sid, json.dumps(files)))
            self._conn.execute(
                "INSERT INTO submissions (id, manifest, decision, status, created_at) VALUES (?, ?, ?, 'pending', ?)",
                (sid, manifest.model_dump_json(), decision.model_dump_json(), now()),
            )

    def get(self, sid: str) -> StoredSubmission:
        row = self._conn.execute("SELECT * FROM submissions WHERE id = ?", (sid,)).fetchone()
        if row is None:
            raise ReviewError(f"unknown submission id: {sid}")
        return self._to_model(row)

    def update_decision(self, sid: str, decision: Decision) -> None:
        with self._conn:
            self._conn.execute("UPDATE submissions SET decision = ? WHERE id = ?", (decision.model_dump_json(), sid))

    def set_status(self, sid: str, status: Status) -> bool:
        """Only a pending submission can be decided. False: it was no longer pending."""
        with self._conn:
            return self._conn.execute("UPDATE submissions SET status = ? WHERE id = ? AND status = 'pending'", (status, sid)).rowcount == 1

    def all(self) -> list[StoredSubmission]:
        rows = self._conn.execute("SELECT * FROM submissions ORDER BY created_at, rowid").fetchall()
        return [self._to_model(r) for r in rows]

    def catalogue(self) -> list[StoredSubmission]:
        rows = self._conn.execute("SELECT * FROM submissions WHERE status = 'approved' ORDER BY created_at").fetchall()
        return [self._to_model(r) for r in rows]

    def _to_model(self, row: sqlite3.Row) -> StoredSubmission:
        files = self._conn.execute("SELECT files FROM artifacts WHERE submission_id = ?", (row["id"],)).fetchone()
        return StoredSubmission(
            files=json.loads(files["files"]) if files else {},
            id=row["id"],
            manifest=Manifest.model_validate_json(row["manifest"]),
            decision=Decision.model_validate_json(row["decision"]),
            status=row["status"],
            created_at=row["created_at"],
        )
