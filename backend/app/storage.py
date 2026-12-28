"""SQLite persistence for past investigations using parameterized queries only."""

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path


class InvestigationStorage:
    """Thin SQLite wrapper for saving and reading investigations."""

    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_db(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS investigations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at TEXT NOT NULL,
                    scenario TEXT NOT NULL,
                    alert TEXT NOT NULL,
                    final_answer TEXT NOT NULL,
                    cause_category TEXT NOT NULL,
                    steps_json TEXT NOT NULL,
                    stopped_reason TEXT NOT NULL,
                    llm_calls INTEGER,
                    total_tokens INTEGER,
                    seconds REAL NOT NULL
                )
                """
            )

    def save(self, investigation: dict) -> int:
        """Insert one investigation using parameterized SQL and return its row id."""
        steps_json = json.dumps(investigation.get("steps", []))
        with self._connect() as conn:
            cursor = conn.execute(
                """
                INSERT INTO investigations (
                    created_at, scenario, alert, final_answer, cause_category,
                    steps_json, stopped_reason, llm_calls, total_tokens, seconds
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    investigation["created_at"],
                    investigation["scenario"],
                    investigation["alert"],
                    investigation["final_answer"],
                    investigation["cause_category"],
                    steps_json,
                    investigation["stopped_reason"],
                    investigation.get("llm_calls"),
                    investigation.get("total_tokens"),
                    float(investigation["seconds"]),
                ),
            )
            return int(cursor.lastrowid)

    def _row_to_dict(self, row: sqlite3.Row) -> dict:
        return {
            "id": row["id"],
            "created_at": row["created_at"],
            "scenario": row["scenario"],
            "alert": row["alert"],
            "final_answer": row["final_answer"],
            "cause_category": row["cause_category"],
            "steps": json.loads(row["steps_json"]),
            "stopped_reason": row["stopped_reason"],
            "llm_calls": row["llm_calls"],
            "total_tokens": row["total_tokens"],
            "seconds": row["seconds"],
        }

    def get(self, investigation_id: int) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM investigations WHERE id = ?",
                (investigation_id,),
            ).fetchone()
        if row is None:
            return None
        return self._row_to_dict(row)

    def list_recent(self, limit: int = 20) -> list[dict]:
        clamped = max(1, min(int(limit), 100))
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM investigations ORDER BY id DESC LIMIT ?",
                (clamped,),
            ).fetchall()
        return [self._row_to_dict(row) for row in rows]
