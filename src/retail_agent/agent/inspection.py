"""Deep dive into one turn: the message exchange from the session store joined with the spans from the trace store.

The messages answer "what did the user, the model and the tools say to each other"; the spans answer "how long did
each step take and which one failed". Both are keyed by the invocation id that the turn's metrics record holds.
"""

import json
from typing import Literal

from google.adk.events import Event
from google.adk.sessions import BaseSessionService
from pydantic import BaseModel, ConfigDict

from retail_agent.agent.analyst import APP_NAME
from retail_agent.domain.trace import TraceReader, TraceSpan
from retail_agent.domain.turn_metrics import MetricsStore, TurnRecord

MAX_TEXT = 600


class Message(BaseModel):
    model_config = ConfigDict(frozen=True)

    author: str
    kind: Literal["thought", "text", "tool_call", "tool_result"]
    text: str


class TurnInspection(BaseModel):
    model_config = ConfigDict(frozen=True)

    record: TurnRecord
    messages: tuple[Message, ...]
    spans: tuple[TraceSpan, ...]


class TurnInspector:
    def __init__(self, session_service: BaseSessionService, traces: TraceReader, metrics: MetricsStore) -> None:
        self._session_service = session_service
        self._traces = traces
        self._metrics = metrics

    async def inspect(self, invocation_id: str | None) -> TurnInspection:
        """The turn with `invocation_id`, or the most recent turn when it is None."""
        record = self._find_record(invocation_id)
        session = await self._session_service.get_session(
            app_name=APP_NAME, user_id=record.user_id, session_id=record.session_id
        )
        events = [event for event in (session.events if session else []) if event.invocation_id == record.invocation_id]
        messages = tuple(message for event in events for message in messages_of(event))
        spans = self._traces.spans_for(record.session_id, record.invocation_id)
        return TurnInspection(record=record, messages=messages, spans=spans)

    def _find_record(self, invocation_id: str | None) -> TurnRecord:
        recent = self._metrics.recent(limit=500)
        matches = [turn for turn in recent if invocation_id in (None, turn.invocation_id)]
        if not matches:
            raise LookupError(f"no recorded turn {invocation_id or ''}".strip())
        return matches[0]


def messages_of(event: Event) -> list[Message]:
    author = event.author or "unknown"
    messages: list[Message] = []
    for part in event.content.parts or [] if event.content else []:
        if part.text:
            kind: Literal["thought", "text"] = "thought" if part.thought else "text"
            messages.append(Message(author=author, kind=kind, text=clip(part.text)))
        if part.function_call:
            args = json.dumps(part.function_call.args or {}, ensure_ascii=False)
            messages.append(Message(author=author, kind="tool_call", text=clip(f"{part.function_call.name}({args})")))
        if part.function_response:
            response = part.function_response.response or {}
            messages.append(Message(author="tool", kind="tool_result", text=clip(describe_result(response))))
    return messages


def describe_result(response: dict[str, object]) -> str:
    if "confirmed" in response:
        return f"confirmed={str(response['confirmed']).lower()}"
    status = response.get("status", "?")
    detail = response.get("message") or (f"{response.get('row_count')} rows" if "row_count" in response else "")
    return f"status={status} {detail}".strip()


def clip(text: str) -> str:
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT] + "…"
