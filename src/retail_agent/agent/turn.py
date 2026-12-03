"""Runs one user turn through the ADK runner and reports what it cost.

Failures that end a turn (call budget spent, every model unavailable, anything unexpected) become a plain answer for
the user plus a `stop_reason`, so the chat never crashes on them and every failed turn is in the metrics. A turn can
also pause for a human decision (a tool asked for confirmation); the result then carries the pending confirmation,
and the next turn resumes with the answer.
"""

import logging
import time
from enum import StrEnum
from typing import Any

from google.adk.agents.invocation_context import LlmCallsLimitExceededError
from google.adk.agents.run_config import RunConfig
from google.adk.events import Event
from google.adk.plugins.reflect_retry_tool_plugin import ToolFailureResponse
from google.adk.runners import Runner
from google.adk.telemetry.context import ContentCapturingMode, TelemetryConfig
from google.genai import errors as genai_errors
from google.genai import types
from pydantic import BaseModel, ConfigDict

from retail_agent.agent.analysis_tools import RETRYABLE_STATUSES

logger = logging.getLogger(__name__)

QUERY_TOOL_NAME = "run_query"
CONFIRMATION_CALL_NAME = "adk_request_confirmation"
# Marker the retry plugin puts on the reflection message that replaces a failed tool result.
REFLECTION_RESPONSE_TYPE = ToolFailureResponse().response_type


class StopReason(StrEnum):
    ANSWERED = "answered"
    AWAITING_CONFIRMATION = "awaiting_confirmation"
    CALL_BUDGET_EXHAUSTED = "call_budget_exhausted"
    MODEL_UNAVAILABLE = "model_unavailable"
    FAILED = "failed"


class PendingConfirmation(BaseModel):
    """A tool paused the run and needs a person's yes or no before it continues."""

    model_config = ConfigDict(frozen=True)

    call_id: str
    hint: str
    payload: Any


class ConfirmationDecision(BaseModel):
    model_config = ConfigDict(frozen=True)

    pending: PendingConfirmation
    approved: bool


class TurnResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    answer: str
    stop_reason: StopReason
    llm_calls: int
    queries: int
    rejected_queries: int
    invalid_queries: int
    redacted_cells: int
    input_tokens: int
    cached_tokens: int
    models: tuple[str, ...]
    seconds: float
    invocation_id: str
    pending_confirmations: tuple[PendingConfirmation, ...] = ()


class _TurnTally:
    def __init__(self) -> None:
        self.answer_parts: list[str] = []
        self.llm_calls = 0
        self.queries = 0
        self.input_tokens = 0
        self.cached_tokens = 0
        self.models: list[str] = []
        self.pending: list[PendingConfirmation] = []
        self.invocation_id = ""
        self.query_statuses: list[str] = []
        self.redacted_cells = 0

    def record(self, event: Event) -> None:
        self.invocation_id = self.invocation_id or event.invocation_id
        for response in event.get_function_responses():
            if response.name == QUERY_TOOL_NAME and isinstance(response.response, dict):
                self.query_statuses.append(query_status(response.response))
                self.redacted_cells += int(response.response.get("redacted_cells", 0))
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
                pending = PendingConfirmation(
                    call_id=call.id, hint=str(confirmation.get("hint", "")), payload=confirmation.get("payload")
                )
                self.pending.append(pending)
        if event.is_final_response() and event.content and event.content.parts:
            self.answer_parts.extend(part.text for part in event.content.parts if part.text and not part.thought)


def query_status(response: dict[str, Any]) -> str:
    """The query tool's status, also when the retry plugin replaced the result with its reflection message.

    The plugin keeps the original result only as text in `error_details`, so the status is recovered from it.
    """
    if response.get("response_type") != REFLECTION_RESPONSE_TYPE:
        return str(response.get("status", ""))
    details = str(response.get("error_details", ""))
    return next((status for status in RETRYABLE_STATUSES if f"'status': '{status}'" in details), "failed")


def user_message(text: str) -> types.Content:
    return types.Content(role="user", parts=[types.Part(text=text)])


def confirmation_message(decisions: tuple[ConfirmationDecision, ...]) -> types.Content:
    """One reply that answers every confirmation the paused run asked for, so all of them resume together."""
    return types.Content(role="user", parts=[confirmation_part(decision) for decision in decisions])


def confirmation_part(decision: ConfirmationDecision) -> types.Part:
    response = {"confirmed": decision.approved, "payload": decision.pending.payload}
    function_response = types.FunctionResponse(
        id=decision.pending.call_id, name=CONFIRMATION_CALL_NAME, response=response
    )
    return types.Part(function_response=function_response)


def turn_config(max_llm_calls: int, capture_content: bool) -> RunConfig:
    """How every turn runs: the hard step limit, and whether message content goes into trace spans.

    Content stays out of spans by default: the conversation is in the session store, and traces may leave the process.
    Capturing it is a local debugging aid (AGENT_TRACE_CONTENT).
    """
    mode = ContentCapturingMode.SPAN_ONLY if capture_content else ContentCapturingMode.NO_CONTENT
    return RunConfig(max_llm_calls=max_llm_calls, telemetry=TelemetryConfig(capture_message_content=mode))


async def run_turn(
    runner: Runner, user_id: str, session_id: str, message: types.Content, run_config: RunConfig
) -> TurnResult:
    tally = _TurnTally()
    started = time.perf_counter()
    try:
        async for event in runner.run_async(
            user_id=user_id, session_id=session_id, new_message=message, run_config=run_config
        ):
            tally.record(event)
        answer = "".join(tally.answer_parts).strip()
        stop_reason = StopReason.AWAITING_CONFIRMATION if tally.pending else StopReason.ANSWERED
        if not answer and not tally.pending:
            answer = "I could not produce an answer to that question."
    except LlmCallsLimitExceededError:
        logger.warning("Turn stopped after %d LLM calls (limit %d)", tally.llm_calls, run_config.max_llm_calls)
        answer = (
            "I could not finish this analysis within the step limit for one question. "
            "Try narrowing it, for example to one metric or a shorter period."
        )
        stop_reason = StopReason.CALL_BUDGET_EXHAUSTED
    except genai_errors.APIError as error:
        logger.warning("Language model unavailable (%s): %s", error.code, error.message)
        answer = "The language model is unavailable right now (rate limit or outage). Please try again in a minute."
        stop_reason = StopReason.MODEL_UNAVAILABLE
    except Exception:
        logger.exception("Turn failed unexpectedly")
        answer = "Something went wrong with that question. Details are in .data/agent.log."
        stop_reason = StopReason.FAILED
    return TurnResult(
        answer=answer,
        stop_reason=stop_reason,
        llm_calls=tally.llm_calls,
        queries=tally.queries,
        rejected_queries=tally.query_statuses.count("rejected"),
        invalid_queries=tally.query_statuses.count("invalid"),
        redacted_cells=tally.redacted_cells,
        input_tokens=tally.input_tokens,
        cached_tokens=tally.cached_tokens,
        models=tuple(tally.models),
        seconds=round(time.perf_counter() - started, 1),
        invocation_id=tally.invocation_id,
        pending_confirmations=tuple(tally.pending),
    )
