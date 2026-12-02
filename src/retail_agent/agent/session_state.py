"""What the agent keeps in ADK session state about the user.

Written once by the application when the session is created and never by the model or tools, so the user's
brand access cannot be changed from inside the conversation.
"""

from collections.abc import Mapping
from typing import Any

from google.adk.sessions.state import State

from retail_agent.domain.user_directory import UserProfile
from retail_agent.domain.user_scope import UserScope

USER_SCOPE_KEY = "user_scope"
USER_DISPLAY_NAME_KEY = "user_display_name"
RECENT_ANALYSIS_KEY = "recent_analysis"

SessionStateView = Mapping[str, Any] | State


def initial_session_state(profile: UserProfile) -> dict[str, Any]:
    return {
        USER_SCOPE_KEY: profile.scope.model_dump(mode="json"),
        USER_DISPLAY_NAME_KEY: profile.display_name,
    }


def read_user_scope(state: SessionStateView) -> UserScope:
    return UserScope.model_validate(state[USER_SCOPE_KEY])


def read_display_name(state: SessionStateView) -> str:
    return str(state[USER_DISPLAY_NAME_KEY])


def record_query(state: State, invocation_id: str, call_id: str, question: str, sql: str) -> None:
    """Remembers the queries the latest analysis ran, so a saved report carries the SQL that produced it.

    Written by the application (the query tool), never by the model. A new turn that queries starts a new record.
    Queries are keyed by tool call id, not appended to a list: parallel tool calls each write a state delta on the same
    base, and ADK deep-merges those deltas, which joins dictionaries but replaces lists.
    """
    previous = state.get(RECENT_ANALYSIS_KEY) or {}
    queries = dict(previous.get("sql", {})) if previous.get("invocation_id") == invocation_id else {}
    queries[call_id] = sql
    state[RECENT_ANALYSIS_KEY] = {"invocation_id": invocation_id, "question": question, "sql": queries}


def read_recent_analysis(state: SessionStateView) -> tuple[str, tuple[str, ...]]:
    """The question and SQL of the latest turn that ran queries; empty when none has."""
    recent = state.get(RECENT_ANALYSIS_KEY) or {}
    return str(recent.get("question", "")), tuple(recent.get("sql", {}).values())
