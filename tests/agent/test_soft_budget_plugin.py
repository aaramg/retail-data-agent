from google.adk.models.llm_request import LlmRequest
from google.genai import types

from retail_agent.agent.soft_budget_plugin import FINAL_STEP_NOTE, SoftBudgetPlugin, force_final_answer

QUERY_TOOL = types.Tool(function_declarations=[types.FunctionDeclaration(name="run_query", description="Runs SQL.")])


def request_with_tools() -> LlmRequest:
    return LlmRequest(
        contents=[types.Content(role="user", parts=[types.Part(text="Revenue by month?")])],
        config=types.GenerateContentConfig(tools=[QUERY_TOOL]),
    )


def test_soft_budget_plugin_counts_calls_per_invocation() -> None:
    plugin = SoftBudgetPlugin(max_llm_calls=3)

    for invocation_id in ("turn-a", "turn-a", "turn-b"):
        plugin.register_call(invocation_id)

    assert (plugin.calls_made("turn-a"), plugin.calls_made("turn-b"), plugin.calls_made("turn-c")) == (2, 1, 0)


def test_force_final_answer_disables_function_calling() -> None:
    request = request_with_tools()

    force_final_answer(request)

    assert request.config.tool_config is not None
    assert request.config.tool_config.function_calling_config is not None
    assert request.config.tool_config.function_calling_config.mode == types.FunctionCallingConfigMode.NONE


def test_force_final_answer_keeps_tool_declarations_for_the_cache() -> None:
    request = request_with_tools()

    force_final_answer(request)

    assert request.config.tools == [QUERY_TOOL]


def test_force_final_answer_tells_the_model_why_at_the_end() -> None:
    request = request_with_tools()

    force_final_answer(request)

    last = request.contents[-1]
    assert last.role == "user"
    assert last.parts is not None
    assert last.parts[0].text == FINAL_STEP_NOTE
