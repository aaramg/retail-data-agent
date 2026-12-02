"""Graceful step budget: the last model call a turn may make cannot call tools, so it must answer with what it has.

ADK's `RunConfig.max_llm_calls` is a hard stop that raises and discards the work gathered so far. This plugin runs
just before that limit: on the final allowed call it switches function calling off. The tool declarations stay in
the request unchanged, because adding or removing tools would invalidate the implicit cache for everything after
them. The hard limit remains as the backstop.
"""

from google.adk.agents.callback_context import CallbackContext
from google.adk.agents.invocation_context import InvocationContext
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.plugins.base_plugin import BasePlugin
from google.genai import types

FINAL_STEP_NOTE = (
    "This is your last step for this question: tools are no longer available. Answer now with the data you already "
    "have, and say briefly what you could not check."
)


class SoftBudgetPlugin(BasePlugin):
    def __init__(self, max_llm_calls: int) -> None:
        super().__init__(name="soft_budget")
        self._max_llm_calls = max_llm_calls
        self._calls_by_invocation: dict[str, int] = {}

    async def before_model_callback(
        self, *, callback_context: CallbackContext, llm_request: LlmRequest
    ) -> LlmResponse | None:
        invocation_id = callback_context.invocation_id
        self.register_call(invocation_id)
        if self.calls_made(invocation_id) >= self._max_llm_calls:
            force_final_answer(llm_request)
        return None

    async def after_run_callback(self, *, invocation_context: InvocationContext) -> None:
        self._calls_by_invocation.pop(invocation_context.invocation_id, None)

    async def on_run_error_callback(self, *, invocation_context: InvocationContext, **_error: Exception) -> None:
        self._calls_by_invocation.pop(invocation_context.invocation_id, None)

    def register_call(self, invocation_id: str) -> None:
        self._calls_by_invocation[invocation_id] = self.calls_made(invocation_id) + 1

    def calls_made(self, invocation_id: str) -> int:
        return self._calls_by_invocation.get(invocation_id, 0)


def force_final_answer(llm_request: LlmRequest) -> None:
    llm_request.config.tool_config = types.ToolConfig(
        function_calling_config=types.FunctionCallingConfig(mode=types.FunctionCallingConfigMode.NONE)
    )
    llm_request.contents.append(types.Content(role="user", parts=[types.Part(text=FINAL_STEP_NOTE)]))
