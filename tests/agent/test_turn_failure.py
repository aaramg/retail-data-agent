"""A turn that fails unexpectedly still ends with an answer and a metrics record, so failures show up in `stats`."""

import asyncio
from collections.abc import AsyncGenerator

from google.adk.models import BaseLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse

from retail_agent.agent.turn import StopReason
from retail_agent.domain.report_library import ReportLibrary
from tests.agent.test_delete_reports_confirmation import open_chat
from tests.fakes import InMemoryMetricsStore, InMemoryReportStore


class BrokenModel(BaseLlm):
    @classmethod
    def supported_models(cls) -> list[str]:
        return [r"broken-.*"]

    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        raise RuntimeError("connection reset")
        yield LlmResponse()


def test_run_turn_unexpected_error_recorded_as_failed_turn() -> None:
    metrics = InMemoryMetricsStore()
    chat = open_chat(ReportLibrary(InMemoryReportStore()), metrics, model=BrokenModel(model="broken-1"))

    result = asyncio.run(chat.ask("Revenue last month?"))

    assert result.stop_reason is StopReason.FAILED
    assert result.answer
    assert [turn.stop_reason for turn in metrics.recent(limit=5)] == ["failed"]
