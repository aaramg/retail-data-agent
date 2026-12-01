"""Runs one user turn through the ADK runner and reports what it cost.

Failures that end a turn (call budget spent, every model unavailable) become a plain answer for the user plus a
`stop_reason`, so the chat never crashes on them. A turn can also pause for a human decision (a tool asked for
confirmation); the result then carries the pending confirmation, and the next turn resumes with the answer.
"""

import logging
import time
from enum import StrEnum
from typing import Any

from google.adk.agents.invocation_context import LlmCallsLimitExceededError
from google.adk.agents.run_config import RunConfig
from google.adk.events import Event
from google.adk.runners import Runner
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, ConfigDict

logger = logging.getLogger(__name__)

QUERY_TOOL_NAME = "run_query"
CONFIRMATION_CALL_NAME = "adk_request_confirmation"


class StopReason(StrEnum):
    ANSWERED = "answered"
    AWAITING_CONFIRMATION = "awaiting_confirmation"
    CALL_BUDGET_EXHAUSTED = "call_budget_exhausted"
    MODEL_UNAVAILABLE = "model_unavailable"


class PendingConfirmation(BaseModel):
    """A tool paused the run and needs a person's yes or no before it continues."""

    model_config = ConfigDict(frozen=True)

    call_id: str
    hint: str
    payload: Any


class TurnResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    answer: str
    stop_reason: StopReason
    llm_calls: int
    queries: int
    input_tokens: int
    cached_tokens: int
    models: tuple[str, ...]
    seconds: float
    pending_confirmation: PendingConfirmation | None = None


class _TurnTally:
    def __init__(self) -> None:
        self.answer_parts: list[str] = []
        self.llm_calls = 0
        self.queries = 0
        self.input_tokens = 0
        self.cached_tokens = 0
        self.models: list[str] = []
        self.pending: PendingConfirmation | None = None

    def record(self, event: Event) -> None:
        if event.usage_metadata is not None and not event.partial:
            self.llm_calls += 1
            self.input_tokens += event.usage_metadata.prompt_token_count or 0
            self.cached_tokens += event.usage_metadata.cached_content_token_count or 0
            if event.model_version and event.model_version not in self.models:
                self.models.append(event.model_version)
        for call in event.get_function_calls():
            self.queries += call.name == QUERY_TOOL_NAME
            if call.name == CONFIRMATION_CALL_NAME and call.id:
                confirmation = (call.args or {}).get("toolConfirmation") or {}
                self.pending = PendingConfirmation(
                    call_id=call.id, hint=str(confirmation.get("hint", "")), payload=confirmation.get("payload")
                )
        if event.is_final_response() and event.content and event.content.parts:
            self.answer_parts.extend(part.text for part in event.content.parts if part.text)


def user_message(text: str) -> types.Content:
    return types.Content(role="user", parts=[types.Part(text=text)])


def confirmation_message(pending: PendingConfirmation, approved: bool) -> types.Content:
    response = {"confirmed": approved, "payload": pending.payload}
    function_response = types.FunctionResponse(id=pending.call_id, name=CONFIRMATION_CALL_NAME, response=response)
    return types.Content(role="user", parts=[types.Part(function_response=function_response)])


async def run_turn(
    runner: Runner, user_id: str, session_id: str, message: types.Content, max_llm_calls: int
) -> TurnResult:
    tally = _TurnTally()
    started = time.perf_counter()
    run_config = RunConfig(max_llm_calls=max_llm_calls)
    try:
        async for event in runner.run_async(
            user_id=user_id, session_id=session_id, new_message=message, run_config=run_config
        ):
            tally.record(event)
        answer = "".join(tally.answer_parts).strip()
        stop_reason = StopReason.AWAITING_CONFIRMATION if tally.pending else StopReason.ANSWERED
        if not answer and tally.pending is None:
            answer = "I could not produce an answer to that question."
    except LlmCallsLimitExceededError:
        logger.warning("Turn stopped after %d LLM calls (limit %d)", tally.llm_calls, max_llm_calls)
        answer = (
            "I could not finish this analysis within the step limit for one question. "
            "Try narrowing it, for example to one metric or a shorter period."
        )
        stop_reason = StopReason.CALL_BUDGET_EXHAUSTED
    except genai_errors.APIError as error:
        logger.warning("Language model unavailable (%s): %s", error.code, error.message)
        answer = "The language model is unavailable right now (rate limit or outage). Please try again in a minute."
        stop_reason = StopReason.MODEL_UNAVAILABLE
    return TurnResult(
        answer=answer,
        stop_reason=stop_reason,
        llm_calls=tally.llm_calls,
        queries=tally.queries,
        input_tokens=tally.input_tokens,
        cached_tokens=tally.cached_tokens,
        models=tuple(tally.models),
        seconds=round(time.perf_counter() - started, 1),
        pending_confirmation=tally.pending,
    )
