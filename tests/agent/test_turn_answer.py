"""The user sees the model's answer, never its reasoning summary (returned when AGENT_SHOW_THOUGHTS is on)."""

import asyncio
from collections.abc import AsyncGenerator

from google.adk.models import BaseLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.genai import types

from retail_agent.domain.report_library import ReportLibrary
from tests.agent.test_delete_reports_confirmation import open_chat
from tests.fakes import InMemoryReportStore


class ThinkingModel(BaseLlm):
    @classmethod
    def supported_models(cls) -> list[str]:
        return [r"thinking-.*"]

    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        parts = [types.Part(text="I should check the date range.", thought=True), types.Part(text="No data yet.")]
        yield LlmResponse(content=types.Content(role="model", parts=parts))


def test_run_turn_answer_excludes_thought_summary() -> None:
    chat = open_chat(ReportLibrary(InMemoryReportStore()), model=ThinkingModel(model="thinking-1"))

    result = asyncio.run(chat.ask("Revenue last month?"))

    assert result.answer == "No data yet."
