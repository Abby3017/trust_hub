import sqlite3

from gate.audit import now


class LikeStore:
    """Who has liked which tool: one like per person per tool. Appreciation from colleagues, kept next to the value figures."""

    def __init__(self, conn: sqlite3.Connection) -> None:
        self._conn = conn

    def add(self, tool_id: str, person: str) -> bool:
        """True when this is a new like; False when the person had already liked the tool."""
        with self._conn:
            return self._conn.execute("INSERT OR IGNORE INTO likes (tool_id, person, ts) VALUES (?, ?, ?)", (tool_id, person, now())).rowcount == 1

    def remove(self, tool_id: str, person: str) -> bool:
        with self._conn:
            return self._conn.execute("DELETE FROM likes WHERE tool_id = ? AND person = ?", (tool_id, person)).rowcount == 1

    def counts(self) -> dict[str, int]:
        return {r["tool_id"]: r["n"] for r in self._conn.execute("SELECT tool_id, COUNT(*) AS n FROM likes GROUP BY tool_id")}

    def by(self, tool_id: str) -> list[str]:
        return [r["person"] for r in self._conn.execute("SELECT person FROM likes WHERE tool_id = ? ORDER BY ts, person", (tool_id,))]
