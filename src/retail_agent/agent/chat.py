"""A conversation with the analyst for one user, hiding ADK runners and sessions from the presentation layer."""

from google.adk.runners import Runner
from google.genai import types

from retail_agent.agent.analyst import APP_NAME
from retail_agent.agent.session_state import initial_session_state
from retail_agent.agent.turn import PendingConfirmation, TurnResult, confirmation_message, run_turn, user_message
from retail_agent.domain.user_directory import UserDirectory, UserProfile


class ChatSession:
    def __init__(self, runner: Runner, profile: UserProfile, session_id: str, max_llm_calls: int) -> None:
        self._runner = runner
        self._session_id = session_id
        self._max_llm_calls = max_llm_calls
        self.profile = profile

    async def ask(self, text: str) -> TurnResult:
        return await self._run(user_message(text))

    async def decide(self, pending: PendingConfirmation, approved: bool) -> TurnResult:
        """Resumes a paused run with the person's decision on a confirmation request."""
        return await self._run(confirmation_message(pending, approved))

    async def _run(self, message: types.Content) -> TurnResult:
        return await run_turn(self._runner, self.profile.scope.user_id, self._session_id, message, self._max_llm_calls)


class AnalystChat:
    def __init__(self, runner: Runner, directory: UserDirectory, max_llm_calls: int) -> None:
        self._runner = runner
        self._directory = directory
        self._max_llm_calls = max_llm_calls

    async def open(self, user_id: str) -> ChatSession:
        profile = self._directory.get(user_id)
        session = await self._runner.session_service.create_session(
            app_name=APP_NAME, user_id=user_id, state=initial_session_state(profile)
        )
        return ChatSession(self._runner, profile, session.id, self._max_llm_calls)
