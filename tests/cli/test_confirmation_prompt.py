import asyncio

import pytest

from retail_agent.cli.main import read_approval


class ScriptedPrompt:
    def __init__(self, answer: str | BaseException) -> None:
        self._answer = answer

    async def prompt_async(self, _message: str) -> str:
        if isinstance(self._answer, BaseException):
            raise self._answer
        return self._answer


@pytest.mark.parametrize("answer", ["yes", " Y "])
def test_read_approval_explicit_yes_approves(answer: str) -> None:
    assert asyncio.run(read_approval(ScriptedPrompt(answer))) is True


@pytest.mark.parametrize("answer", ["no", "", "sure", KeyboardInterrupt(), EOFError()])
def test_read_approval_anything_else_or_interrupt_cancels(answer: str | BaseException) -> None:
    assert asyncio.run(read_approval(ScriptedPrompt(answer))) is False
