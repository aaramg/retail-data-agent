from typing import Any

from google.adk.flows.llm_flows.functions import deep_merge_dicts
from google.adk.sessions.state import State

from retail_agent.agent.session_state import read_recent_analysis, record_query


def apply_tool_calls(session_state: dict[str, Any], *calls: tuple[str, str, str]) -> None:
    """Runs record_query for tool calls made in parallel, the way ADK does: each call writes its own state delta on
    the same base, the deltas are deep-merged, and the merged delta is applied to the session's top-level keys."""
    merged: dict[str, Any] = {}
    for invocation_id, call_id, sql in calls:
        delta: dict[str, Any] = {}
        record_query(State(session_state, delta), invocation_id, call_id, "Compare two brands", sql)
        merged = deep_merge_dicts(merged, delta)
    session_state.update(merged)


def test_record_query_parallel_calls_keep_every_query() -> None:
    session_state: dict[str, Any] = {}

    apply_tool_calls(session_state, ("inv-1", "call-a", "SELECT 1"), ("inv-1", "call-b", "SELECT 2"))

    assert read_recent_analysis(session_state) == ("Compare two brands", ("SELECT 1", "SELECT 2"))


def test_record_query_later_step_of_same_turn_adds_to_its_queries() -> None:
    session_state: dict[str, Any] = {}
    apply_tool_calls(session_state, ("inv-1", "call-a", "SELECT 1"))

    apply_tool_calls(session_state, ("inv-1", "call-b", "SELECT 2"))

    assert read_recent_analysis(session_state)[1] == ("SELECT 1", "SELECT 2")


def test_record_query_new_turn_starts_a_new_record() -> None:
    session_state: dict[str, Any] = {}
    apply_tool_calls(session_state, ("inv-1", "call-a", "SELECT 1"))

    apply_tool_calls(session_state, ("inv-2", "call-b", "SELECT 2"), ("inv-2", "call-c", "SELECT 3"))

    assert read_recent_analysis(session_state)[1] == ("SELECT 2", "SELECT 3")
