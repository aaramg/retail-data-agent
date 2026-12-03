"""A conversation with the analyst for one user, hiding ADK runners and sessions from the presentation layer.

Every turn, including a resumed confirmation, is recorded as a metrics record keyed by its invocation id, which is
also how `retail-agent trace` finds the turn's messages and spans.
"""

from datetime import UTC, datetime

from google.adk.agents.run_config import RunConfig
from google.adk.runners import Runner
from google.genai import types

from retail_agent.agent.analyst import APP_NAME
from retail_agent.agent.session_state import initial_session_state
from retail_agent.agent.turn import ConfirmationDecision, TurnResult, confirmation_message, run_turn, user_message
from retail_agent.domain.turn_metrics import MetricsStore, TurnRecord
from retail_agent.domain.user_directory import UserDirectory, UserProfile


class ChatSession:
    def __init__(
        self,
        runner: Runner,
        metrics: MetricsStore,
        profile: UserProfile,
        session_id: str,
        run_config: RunConfig,
        primary_model: str,
    ) -> None:
        self._runner = runner
        self._metrics = metrics
        self._session_id = session_id
        self._run_config = run_config
        self._primary_model = primary_model
        self.profile = profile

    async def ask(self, text: str) -> TurnResult:
        return await self._run(user_message(text), question=text)

    async def decide(self, decisions: tuple[ConfirmationDecision, ...]) -> TurnResult:
        """Resumes a paused run with the person's decision on each of its confirmation requests."""
        outcome = ", ".join("approved" if decision.approved else "declined" for decision in decisions)
        return await self._run(confirmation_message(decisions), question=f"(confirmation {outcome})")

    async def _run(self, message: types.Content, question: str) -> TurnResult:
        user_id = self.profile.scope.user_id
        result = await run_turn(self._runner, user_id, self._session_id, message, self._run_config)
        self._metrics.record(self._record_of(result, question))
        return result

    def _record_of(self, result: TurnResult, question: str) -> TurnRecord:
        return TurnRecord(
            recorded_at=datetime.now(UTC),
            user_id=self.profile.scope.user_id,
            session_id=self._session_id,
            invocation_id=result.invocation_id,
            question=question,
            stop_reason=result.stop_reason.value,
            steps=result.llm_calls,
            queries=result.queries,
            rejected_queries=result.rejected_queries,
            invalid_queries=result.invalid_queries,
            redacted_cells=result.redacted_cells,
            input_tokens=result.input_tokens,
            cached_tokens=result.cached_tokens,
            seconds=result.seconds,
            models=result.models,
            fallback_used=any(not model.startswith(self._primary_model) for model in result.models),
        )


class AnalystChat:
    def __init__(
        self, runner: Runner, directory: UserDirectory, metrics: MetricsStore, run_config: RunConfig, primary_model: str
    ) -> None:
        self._runner = runner
        self._directory = directory
        self._metrics = metrics
        self._run_config = run_config
        self._primary_model = primary_model

    async def open(self, user_id: str) -> ChatSession:
        profile = self._directory.get(user_id)
        session = await self._runner.session_service.create_session(
            app_name=APP_NAME, user_id=user_id, state=initial_session_state(profile)
        )
        return ChatSession(
            self._runner, self._metrics, profile, session.id, self._run_config, primary_model=self._primary_model
        )
