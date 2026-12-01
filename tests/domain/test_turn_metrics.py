from datetime import UTC, datetime

from retail_agent.domain.turn_metrics import TurnRecord, percentile, summarize


def turn(**overrides: object) -> TurnRecord:
    fields: dict[str, object] = {
        "recorded_at": datetime(2026, 12, 1, tzinfo=UTC),
        "user_id": "ann",
        "session_id": "s1",
        "invocation_id": "e-1",
        "question": "q",
        "stop_reason": "answered",
        "steps": 2,
        "queries": 1,
        "rejected_queries": 0,
        "invalid_queries": 0,
        "redacted_cells": 0,
        "input_tokens": 1000,
        "cached_tokens": 0,
        "seconds": 4.0,
        "models": ("gemini-3.5-flash-lite",),
        "fallback_used": False,
    }
    return TurnRecord.model_validate(fields | overrides)


def test_summarize_counts_failure_signals_per_turn() -> None:
    turns = (
        turn(rejected_queries=2),
        turn(invalid_queries=1, fallback_used=True),
        turn(redacted_cells=3, stop_reason="call_budget_exhausted"),
        turn(),
    )

    summary = summarize(turns)

    assert summary.turns == 4
    assert summary.stop_reasons == {"answered": 3, "call_budget_exhausted": 1}
    assert summary.turns_with_rejected_sql == 1
    assert summary.turns_with_invalid_sql == 1
    assert summary.turns_with_redactions == 1
    assert summary.turns_on_fallback_model == 1


def test_summarize_cache_hit_ratio_is_cached_over_input_tokens() -> None:
    summary = summarize((turn(input_tokens=1000, cached_tokens=250), turn(input_tokens=1000, cached_tokens=750)))

    assert summary.cache_hit_ratio == 0.5


def test_summarize_no_turns_gives_zeroes() -> None:
    summary = summarize(())

    assert summary.turns == 0
    assert summary.p95_seconds == 0.0


def test_percentile_nearest_rank() -> None:
    values = [float(second) for second in range(1, 21)]

    assert percentile(values, 50) == 10.0
    assert percentile(values, 95) == 19.0
