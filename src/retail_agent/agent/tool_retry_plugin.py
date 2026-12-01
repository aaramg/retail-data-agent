"""Bounded self-correction for queries that the policy or BigQuery refused.

Our tools report correctable failures as results ("rejected", "invalid") rather than exceptions, so the model can
read the message. This plugin counts those results as failures, so ADK's reflect-and-retry budget applies to them.
"""

from typing import Any

from google.adk.plugins import ReflectAndRetryToolPlugin

from retail_agent.agent.analysis_tools import RETRYABLE_STATUSES


class ToolResultRetryPlugin(ReflectAndRetryToolPlugin):
    async def extract_error_from_result(self, *, result: Any, **_context: Any) -> dict[str, Any] | None:
        if isinstance(result, dict) and result.get("status") in RETRYABLE_STATUSES:
            return result
        return None
