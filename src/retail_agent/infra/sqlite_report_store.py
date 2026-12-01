"""Saved reports in a local SQLite file. One connection per operation keeps it safe to call from worker threads.

Prototype shortcut (docs/HLD.md section 8, items 1, 3 and 4): production uses SQLAlchemy with Alembic migrations on
Cloud SQL, searches in the database, and keeps an audit table of deletions.
"""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path

from retail_agent.domain.report_library import Report, ReportStore

_SCHEMA = """
CREATE TABLE IF NOT EXISTS reports (
    report_id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    conversation_id TEXT NOT NULL,
    title TEXT NOT NULL,
    question TEXT NOT NULL,
    sql_json TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS reports_by_owner ON reports (owner_id, created_at);
"""


class SqliteReportStore(ReportStore):
    def __init__(self, path: Path) -> None:
        self._path = path
        with self._connection() as connection:
            connection.executescript(_SCHEMA)

    def save(self, report: Report) -> None:
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO reports VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    report.report_id,
                    report.owner_id,
                    report.conversation_id,
                    report.title,
                    report.question,
                    json.dumps(list(report.sql)),
                    report.content,
                    report.created_at.isoformat(),
                ),
            )

    def for_owner(self, owner_id: str) -> tuple[Report, ...]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT * FROM reports WHERE owner_id = ? ORDER BY created_at DESC", (owner_id,)
            ).fetchall()
        return tuple(to_report(row) for row in rows)

    def delete(self, owner_id: str, report_ids: frozenset[str]) -> int:
        if not report_ids:
            return 0
        # Only "?" placeholders are interpolated; every value is bound as a parameter.
        placeholders = ", ".join("?" for _ in report_ids)
        with self._connection() as connection:
            cursor = connection.execute(
                f"DELETE FROM reports WHERE owner_id = ? AND report_id IN ({placeholders})",
                (owner_id, *sorted(report_ids)),
            )
        return cursor.rowcount

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self._path)) as connection, connection:
            connection.row_factory = sqlite3.Row
            yield connection


def to_report(row: sqlite3.Row) -> Report:
    return Report(
        report_id=row["report_id"],
        owner_id=row["owner_id"],
        conversation_id=row["conversation_id"],
        title=row["title"],
        question=row["question"],
        sql=tuple(json.loads(row["sql_json"])),
        content=row["content"],
        created_at=datetime.fromisoformat(row["created_at"]),
    )
