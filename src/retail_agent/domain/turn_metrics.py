"""Agent-level metrics: one record per turn, and the summary that tells us whether and why the agent is failing.

Each signal answers an operational question:
- stop reasons: is the agent answering, or running out of steps or models?
- rejected / invalid queries: how often the model writes SQL the policy or BigQuery refuses (self-correction load)
- redacted cells: did personal data reach the result sanitizer, meaning the SQL policy has a gap?
- fallback use: is the primary model rate-limited or down?
- steps, tokens, cache hits, latency: cost and user experience
"""

import math
import statistics
from abc import ABC, abstractmethod
from datetime import datetime

from pydantic import BaseModel, ConfigDict


class TurnRecord(BaseModel):
    model_config = ConfigDict(frozen=True)

    recorded_at: datetime
    user_id: str
    session_id: str
    invocation_id: str
    question: str
    stop_reason: str
    steps: int
    queries: int
    rejected_queries: int
    invalid_queries: int
    redacted_cells: int
    input_tokens: int
    cached_tokens: int
    seconds: float
    models: tuple[str, ...]
    fallback_used: bool


class MetricsStore(ABC):
    @abstractmethod
    def record(self, turn: TurnRecord) -> None:
        """Stores one turn."""

    @abstractmethod
    def recent(self, limit: int) -> tuple[TurnRecord, ...]:
        """The most recent turns, newest first."""


class MetricsSummary(BaseModel):
    model_config = ConfigDict(frozen=True)

    turns: int
    stop_reasons: dict[str, int]
    turns_with_rejected_sql: int
    turns_with_invalid_sql: int
    turns_with_redactions: int
    turns_on_fallback_model: int
    average_steps: float
    p50_seconds: float
    p95_seconds: float
    input_tokens: int
    cache_hit_ratio: float


def summarize(turns: tuple[TurnRecord, ...]) -> MetricsSummary:
    stop_reasons: dict[str, int] = {}
    for turn in turns:
        stop_reasons[turn.stop_reason] = stop_reasons.get(turn.stop_reason, 0) + 1
    input_tokens = sum(turn.input_tokens for turn in turns)
    return MetricsSummary(
        turns=len(turns),
        stop_reasons=stop_reasons,
        turns_with_rejected_sql=sum(turn.rejected_queries > 0 for turn in turns),
        turns_with_invalid_sql=sum(turn.invalid_queries > 0 for turn in turns),
        turns_with_redactions=sum(turn.redacted_cells > 0 for turn in turns),
        turns_on_fallback_model=sum(turn.fallback_used for turn in turns),
        average_steps=round(statistics.fmean(turn.steps for turn in turns), 1) if turns else 0.0,
        p50_seconds=percentile([turn.seconds for turn in turns], 50),
        p95_seconds=percentile([turn.seconds for turn in turns], 95),
        input_tokens=input_tokens,
        cache_hit_ratio=round(sum(turn.cached_tokens for turn in turns) / input_tokens, 3) if input_tokens else 0.0,
    )


def percentile(values: list[float], rank: int) -> float:
    """Nearest-rank percentile: the smallest value with at least `rank` percent of values at or below it."""
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, math.ceil(rank / 100 * len(ordered)) - 1)
    return ordered[index]
