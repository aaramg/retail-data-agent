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
