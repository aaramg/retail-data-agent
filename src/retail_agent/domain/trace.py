"""The timing side of a turn: OpenTelemetry spans reduced to what a person debugging the agent needs to read."""

from abc import ABC, abstractmethod

from pydantic import BaseModel, ConfigDict


class TraceSpan(BaseModel):
    model_config = ConfigDict(frozen=True)

    span_id: str
    parent_span_id: str | None
    name: str
    start_ns: int
    end_ns: int
    error: str | None

    @property
    def milliseconds(self) -> int:
        return (self.end_ns - self.start_ns) // 1_000_000


class TraceReader(ABC):
    @abstractmethod
    def spans_for(self, session_id: str, invocation_id: str) -> tuple[TraceSpan, ...]:
        """Spans of one invocation, in start order."""
