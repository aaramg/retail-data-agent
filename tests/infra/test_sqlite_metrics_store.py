from datetime import UTC, datetime
from pathlib import Path

from retail_agent.domain.turn_metrics import TurnRecord
from retail_agent.infra.sqlite_metrics_store import SqliteMetricsStore


def record(invocation_id: str, minute: int) -> TurnRecord:
    return TurnRecord(
        recorded_at=datetime(2026, 12, 1, 12, minute, tzinfo=UTC),
        user_id="ann",
        session_id="s1",
        invocation_id=invocation_id,
        question="Revenue by month?",
        stop_reason="answered",
        steps=3,
        queries=2,
        rejected_queries=1,
        invalid_queries=0,
        redacted_cells=0,
        input_tokens=4200,
        cached_tokens=100,
        seconds=6.5,
        models=("gemini-3.5-flash-lite",),
        fallback_used=False,
    )


def test_sqlite_metrics_store_round_trip_newest_first(tmp_path: Path) -> None:
    store = SqliteMetricsStore(tmp_path / "metrics.db")
    older, newer = record("e-1", 1), record("e-2", 2)
    store.record(older)
    store.record(newer)

    assert store.recent(limit=10) == (newer, older)


def test_sqlite_metrics_store_limit_applies(tmp_path: Path) -> None:
    store = SqliteMetricsStore(tmp_path / "metrics.db")
    for minute in range(5):
        store.record(record(f"e-{minute}", minute))

    assert len(store.recent(limit=2)) == 2
