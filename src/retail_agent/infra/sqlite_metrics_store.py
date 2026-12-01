"""Turn metrics in a local SQLite file, so `retail-agent stats` can summarize across runs.

Prototype shortcut (docs/HLD.md section 8, item 12): production emits these as metrics to Cloud Monitoring and
BigQuery Agent Analytics, with alerts on the failure signals.
"""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path

from retail_agent.domain.turn_metrics import MetricsStore, TurnRecord

_SCHEMA = """
CREATE TABLE IF NOT EXISTS turns (
    recorded_at TEXT NOT NULL,
    user_id TEXT NOT NULL,
    session_id TEXT NOT NULL,
    invocation_id TEXT NOT NULL,
    question TEXT NOT NULL,
    stop_reason TEXT NOT NULL,
    steps INTEGER NOT NULL,
    queries INTEGER NOT NULL,
    rejected_queries INTEGER NOT NULL,
    invalid_queries INTEGER NOT NULL,
    redacted_cells INTEGER NOT NULL,
    input_tokens INTEGER NOT NULL,
    cached_tokens INTEGER NOT NULL,
    seconds REAL NOT NULL,
    models_json TEXT NOT NULL,
    fallback_used INTEGER NOT NULL
);
"""


class SqliteMetricsStore(MetricsStore):
    def __init__(self, path: Path) -> None:
        self._path = path
        with self._connection() as connection:
            connection.executescript(_SCHEMA)

    def record(self, turn: TurnRecord) -> None:
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO turns VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    turn.recorded_at.isoformat(),
                    turn.user_id,
                    turn.session_id,
                    turn.invocation_id,
                    turn.question,
                    turn.stop_reason,
                    turn.steps,
                    turn.queries,
                    turn.rejected_queries,
                    turn.invalid_queries,
                    turn.redacted_cells,
                    turn.input_tokens,
                    turn.cached_tokens,
                    turn.seconds,
                    json.dumps(list(turn.models)),
                    int(turn.fallback_used),
                ),
            )

    def recent(self, limit: int) -> tuple[TurnRecord, ...]:
        with self._connection() as connection:
            rows = connection.execute("SELECT * FROM turns ORDER BY recorded_at DESC LIMIT ?", (limit,)).fetchall()
        return tuple(to_turn(row) for row in rows)

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self._path)) as connection, connection:
            connection.row_factory = sqlite3.Row
            yield connection


def to_turn(row: sqlite3.Row) -> TurnRecord:
    fields = dict(row)
    fields["recorded_at"] = datetime.fromisoformat(fields["recorded_at"])
    fields["models"] = tuple(json.loads(fields.pop("models_json")))
    fields["fallback_used"] = bool(fields["fallback_used"])
    return TurnRecord.model_validate(fields)
