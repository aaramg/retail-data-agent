"""Assembles the analyst agent and its ADK app. Construction only; behavior lives in tools, plugins and the domain."""

from google.adk.agents import LlmAgent
from google.adk.apps import App
from google.adk.models import BaseLlm
from google.adk.tools.function_tool import FunctionTool

from retail_agent.agent.analysis_tools import AnalysisTools
from retail_agent.agent.instruction import AnalystInstruction
from retail_agent.agent.soft_budget_plugin import SoftBudgetPlugin
from retail_agent.agent.tool_retry_plugin import ToolResultRetryPlugin

APP_NAME = "retail_data_agent"


def build_analyst_app(
    model: BaseLlm,
    instruction: AnalystInstruction,
    tools: AnalysisTools,
    max_tool_retries: int,
    max_llm_calls: int,
) -> App:
    analyst = LlmAgent(
        name="analyst",
        description="Answers executives' questions about sales, products and customers from BigQuery data.",
        model=model,
        instruction=instruction,
        tools=[FunctionTool(tools.run_query)],
    )
    retry_plugin = ToolResultRetryPlugin(max_retries=max_tool_retries, throw_exception_if_retry_exceeded=False)
    return App(name=APP_NAME, root_agent=analyst, plugins=[retry_plugin, SoftBudgetPlugin(max_llm_calls)])
