"""Human-in-the-loop deletion, end to end through the real ADK runner with a scripted model instead of Gemini.

The model asks to delete; the run pauses with the exact list; nothing is deleted until the person answers; yes
deletes exactly that list, anything else deletes nothing.
"""

import asyncio
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from typing import Any

from google.adk.models import BaseLlm, LlmCapabilities
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.runners import Runner
from google.adk.sessions.in_memory_session_service import InMemorySessionService
from google.genai import types

from retail_agent.agent.analysis_tools import AnalysisTools
from retail_agent.agent.analyst import build_analyst_app
from retail_agent.agent.chat import AnalystChat, ChatSession
from retail_agent.agent.instruction import AnalystInstruction
from retail_agent.agent.report_tools import DECLINED, ReportTools
from retail_agent.agent.tool_retry_plugin import ToolResultRetryPlugin
from retail_agent.agent.turn import ConfirmationDecision, StopReason, TurnResult, turn_config
from retail_agent.domain.query_result import QueryResult
from retail_agent.domain.query_service import QueryLimits, QueryService
from retail_agent.domain.report_library import ReportLibrary
from retail_agent.domain.result_sanitizer import ResultSanitizer
from retail_agent.domain.sql_policy import ApprovedQuery, SqlPolicy
from retail_agent.domain.thelook import THELOOK_CATALOG
from retail_agent.domain.user_directory import UnknownUserError, UserDirectory, UserProfile
from retail_agent.domain.user_scope import UserScope
from retail_agent.domain.warehouse import Warehouse
from tests.fakes import InMemoryMetricsStore, InMemoryReportStore


class ScriptedModel(BaseLlm):
    """Makes one tool call (by default: delete reports mentioning "Outerwear"), then reports what the tool returned."""

    tool_name: str = "delete_reports"
    tool_args: dict[str, Any] = {"mentioning": "Outerwear", "conversation": "any"}  # noqa: RUF012  # pydantic copies defaults

    @classmethod
    def supported_models(cls) -> list[str]:
        return [r"scripted-.*"]

    @property
    def capabilities(self) -> LlmCapabilities:
        return LlmCapabilities(output_schema_and_tools=False)

    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        tool_result = last_tool_result(llm_request)
        if tool_result is None:
            call = types.FunctionCall(name=self.tool_name, args=self.tool_args)
            yield LlmResponse(content=types.Content(role="model", parts=[types.Part(function_call=call)]))
        else:
            text = f"Tool said: {tool_result.get('status')}"
            yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text=text)]))


def last_tool_result(llm_request: LlmRequest) -> dict[str, Any] | None:
    parts = llm_request.contents[-1].parts or []
    responses = [part.function_response for part in parts if part.function_response is not None]
    return dict(responses[-1].response or {}) if responses else None


class NoWarehouse(Warehouse):
    def estimate_scan_bytes(self, query: ApprovedQuery) -> int:
        raise AssertionError("not used")

    def run(self, query: ApprovedQuery, max_rows: int) -> QueryResult:
        raise AssertionError("not used")


class OneUser(UserDirectory):
    def get(self, user_id: str) -> UserProfile:
        if user_id != "ann":
            raise UnknownUserError(user_id, ("ann",))
        return UserProfile(display_name="Ann", scope=UserScope.unrestricted("ann"))


def open_chat(
    library: ReportLibrary, metrics: InMemoryMetricsStore | None = None, model: BaseLlm | None = None
) -> ChatSession:
    query_service = QueryService(
        SqlPolicy(THELOOK_CATALOG),
        NoWarehouse(),
        ResultSanitizer(THELOOK_CATALOG),
        QueryLimits(max_scan_bytes=1, max_rows=1),
    )
    app = build_analyst_app(
        model or ScriptedModel(model="scripted-1"),
        AnalystInstruction(THELOOK_CATALOG, max_rows=1),
        AnalysisTools(query_service),
        ReportTools(library),
        max_tool_retries=2,
        max_llm_calls=5,
        thinking_level="minimal",
    )
    runner = Runner(app=app, session_service=InMemorySessionService())
    run_config = turn_config(max_llm_calls=5, capture_content=False)
    chat = AnalystChat(runner, OneUser(), metrics or InMemoryMetricsStore(), run_config, primary_model="scripted")
    return asyncio.run(chat.open("ann"))


def decisions(paused: TurnResult, *approvals: bool) -> tuple[ConfirmationDecision, ...]:
    assert len(paused.pending_confirmations) == len(approvals)
    return tuple(
        ConfirmationDecision(pending=pending, approved=approved)
        for pending, approved in zip(paused.pending_confirmations, approvals, strict=True)
    )


def library_with_reports() -> ReportLibrary:
    library = ReportLibrary(InMemoryReportStore(), clock=lambda: datetime(2026, 12, 1, tzinfo=UTC))
    for title in ("Outerwear Q3", "Outerwear Q4", "Swim season"):
        library.save(library.draft("ann", "earlier", title, "q", (), "body"))
    return library


def test_delete_reports_pauses_with_exact_list_before_deleting() -> None:
    library = library_with_reports()
    chat = open_chat(library)

    result = asyncio.run(chat.ask("Delete my outerwear reports"))

    assert result.stop_reason is StopReason.AWAITING_CONFIRMATION
    [pending] = result.pending_confirmations
    assert "Outerwear Q3" in pending.hint
    assert "Outerwear Q4" in pending.hint
    assert "Swim season" not in pending.hint
    assert len(library.list("ann")) == 3


def test_delete_reports_yes_deletes_exactly_the_listed_reports() -> None:
    library = library_with_reports()
    chat = open_chat(library)
    paused = asyncio.run(chat.ask("Delete my outerwear reports"))

    resumed = asyncio.run(chat.decide(decisions(paused, True)))

    assert [report.title for report in library.list("ann")] == ["Swim season"]
    assert resumed.answer == "Tool said: deleted"


def test_delete_reports_anything_but_yes_deletes_nothing() -> None:
    library = library_with_reports()
    chat = open_chat(library)
    paused = asyncio.run(chat.ask("Delete my outerwear reports"))

    resumed = asyncio.run(chat.decide(decisions(paused, False)))

    assert len(library.list("ann")) == 3
    assert resumed.answer == "Tool said: declined_by_user"


def test_delete_reports_decline_is_not_counted_as_a_tool_failure() -> None:
    plugin = ToolResultRetryPlugin(max_retries=2)

    error = asyncio.run(plugin.extract_error_from_result(result=dict(DECLINED)))

    assert error is None
    assert "not an error" in DECLINED["message"]


def test_delete_reports_pause_and_resume_recorded_as_separate_turns() -> None:
    metrics = InMemoryMetricsStore()
    chat = open_chat(library_with_reports(), metrics)
    paused = asyncio.run(chat.ask("Delete my outerwear reports"))

    asyncio.run(chat.decide(decisions(paused, True)))

    assert [turn.stop_reason for turn in metrics.turns] == ["awaiting_confirmation", "answered"]
    assert metrics.turns[1].question == "(confirmation approved)"
    assert all(turn.invocation_id for turn in metrics.turns)


def test_rejected_query_counted_even_after_retry_plugin_rewrites_the_result() -> None:
    metrics = InMemoryMetricsStore()
    model = ScriptedModel(model="scripted-1", tool_name="run_query", tool_args={"sql": "DELETE FROM orders WHERE TRUE"})
    chat = open_chat(library_with_reports(), metrics, model)

    asyncio.run(chat.ask("Remove all orders"))

    assert metrics.turns[0].rejected_queries == 1


class TwoDeletesModel(ScriptedModel):
    """Asks for two deletions in one response, as a model may for "delete my outerwear and my swim reports"."""

    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        if last_tool_result(llm_request) is not None:
            yield LlmResponse(content=types.Content(role="model", parts=[types.Part(text="Done.")]))
            return
        calls = [
            types.FunctionCall(name="delete_reports", args={"mentioning": subject, "conversation": "any"})
            for subject in ("Outerwear", "Swim")
        ]
        parts = [types.Part(function_call=call) for call in calls]
        yield LlmResponse(content=types.Content(role="model", parts=parts))


def test_delete_reports_two_requests_in_one_response_each_confirmed_separately() -> None:
    library = library_with_reports()
    chat = open_chat(library, model=TwoDeletesModel(model="scripted-2"))
    paused = asyncio.run(chat.ask("Delete my outerwear and my swim reports"))
    assert [("Outerwear" in pending.hint, "Swim" in pending.hint) for pending in paused.pending_confirmations] == [
        (True, False),
        (False, True),
    ]

    asyncio.run(chat.decide(decisions(paused, True, False)))

    assert [report.title for report in library.list("ann")] == ["Swim season"]
