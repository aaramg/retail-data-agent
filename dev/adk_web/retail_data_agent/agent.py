"""Entry point for `adk web` — a development UI only, never part of the product.

Run from the repository root, on the same session store as the CLI:

    adk web --session_service_uri sqlite:///.data/sessions.db dev/adk_web

then open http://localhost:8000/dev-ui/?app=retail_data_agent&userId=ceo. Conversations started in the CLI appear in
the session list with every event (messages, tool calls with their SQL, tool results, state changes). Span timings are
shown for runs made inside `adk web`; CLI runs keep theirs in `retail-agent trace`.

`adk web` creates its own sessions, which lack the user scope the agent requires. The plugin below gives each new
session the profile named by ADK_WEB_USER (default "ceo") from config/users.toml, the same way the CLI does at
login. Production code is unchanged: without a scope the agent still refuses to run. Tracing is left to `adk web`,
which shows every span in its own Trace tab.
"""

import os
from typing import Any

from dishka import make_container
from dotenv import load_dotenv
from google.adk.agents import BaseAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.apps import App
from google.adk.plugins.base_plugin import BasePlugin
from google.genai import types

from retail_agent.agent.session_state import USER_SCOPE_KEY, initial_session_state
from retail_agent.config import Settings
from retail_agent.domain.user_directory import UserDirectory
from retail_agent.wiring import AppProvider


class DevProfilePlugin(BasePlugin):
    """Development only: signs every new `adk web` session in as one profile from the profiles file."""

    def __init__(self, state: dict[str, Any]) -> None:
        super().__init__(name="dev_profile")
        self._state = state

    async def before_agent_callback(
        self, *, callback_context: CallbackContext, **_agent: BaseAgent
    ) -> types.Content | None:
        if USER_SCOPE_KEY not in callback_context.state:
            for key, value in self._state.items():
                callback_context.state[key] = value
        return None


load_dotenv()
_container = make_container(AppProvider(Settings()))
_profile = _container.get(UserDirectory).get(os.getenv("ADK_WEB_USER", "ceo"))
_base = _container.get(App)

app = App(
    name=_base.name,
    root_agent=_base.root_agent,
    plugins=[*_base.plugins, DevProfilePlugin(initial_session_state(_profile))],
)
