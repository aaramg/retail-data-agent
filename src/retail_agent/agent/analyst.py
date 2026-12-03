"""Assembles the analyst agent and its ADK app. Construction only; behavior lives in tools, plugins and the domain."""

from google.adk.agents import LlmAgent
from google.adk.apps import App
from google.adk.models import BaseLlm
from google.adk.tools.function_tool import FunctionTool
from google.genai import types

from retail_agent.agent.analysis_tools import AnalysisTools
from retail_agent.agent.instruction import AnalystInstruction
from retail_agent.agent.report_tools import ReportTools
from retail_agent.agent.soft_budget_plugin import SoftBudgetPlugin
from retail_agent.agent.tool_retry_plugin import ToolResultRetryPlugin

APP_NAME = "retail_data_agent"


def build_analyst_app(
    model: BaseLlm,
    instruction: AnalystInstruction,
    tools: AnalysisTools,
    report_tools: ReportTools,
    max_tool_retries: int,
    max_llm_calls: int,
    thinking_level: str,
    show_thoughts: bool = False,
) -> App:
    analyst = LlmAgent(
        name="analyst",
        description="Answers executives' questions about sales, products and customers from BigQuery data.",
        model=model,
        instruction=instruction,
        tools=[
            FunctionTool(tools.run_query),
            FunctionTool(report_tools.save_report),
            FunctionTool(report_tools.list_reports),
            FunctionTool(report_tools.delete_reports),
        ],
        generate_content_config=reasoning_config(thinking_level, show_thoughts),
    )
    retry_plugin = ToolResultRetryPlugin(max_retries=max_tool_retries, throw_exception_if_retry_exceeded=False)
    return App(name=APP_NAME, root_agent=analyst, plugins=[retry_plugin, SoftBudgetPlugin(max_llm_calls)])


def reasoning_config(thinking_level: str, show_thoughts: bool) -> types.GenerateContentConfig:
    """Reasoning depth is a parameter, not prose. It stays fixed for the whole conversation, because changing it
    invalidates the implicit cache. `show_thoughts` returns a summary of the reasoning, for debugging."""
    thinking = types.ThinkingConfig(
        thinking_level=types.ThinkingLevel(thinking_level.upper()), include_thoughts=show_thoughts
    )
    return types.GenerateContentConfig(thinking_config=thinking)
