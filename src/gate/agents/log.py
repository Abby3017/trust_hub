import sqlite3

from gate.agents.models import AgentCall, AuditVerdict
from gate.audit import now


class AgentLog:
    """Every AI call made for a submission, in order. Part of the audit trail."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def record(self, call: AgentCall) -> AgentCall:
        with self._conn:
            cursor = self._conn.execute("INSERT INTO agent_calls (submission_id, agent, ts, data) VALUES (?, ?, ?, ?)", (call.submission_id, call.agent, now(), call.model_dump_json()))
        return call.model_copy(update={"id": cursor.lastrowid})

    def calls(self, submission_id: str) -> list[AgentCall]:
        rows = self._conn.execute("SELECT id, data FROM agent_calls WHERE submission_id = ? ORDER BY id", (submission_id,)).fetchall()
        return [AgentCall.model_validate_json(r["data"]).model_copy(update={"id": r["id"]}) for r in rows]

    def latest(self, submission_id: str, agent: str) -> AgentCall | None:
        rows = [c for c in self.calls(submission_id) if c.agent == agent]
        return rows[-1] if rows else None

    def set_audit(self, call_id: int, verdict: AuditVerdict) -> None:
        row = self._conn.execute("SELECT data FROM agent_calls WHERE id = ?", (call_id,)).fetchone()
        call = AgentCall.model_validate_json(row["data"]).model_copy(update={"audit": verdict})
        with self._conn:
            self._conn.execute("UPDATE agent_calls SET data = ? WHERE id = ?", (call.model_dump_json(), call_id))
