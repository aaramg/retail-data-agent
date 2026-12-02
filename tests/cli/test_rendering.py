"""Text from the model, the user or an error is printed literally: square brackets are not Rich markup."""

from collections.abc import Callable

from rich.console import Console

from retail_agent.agent.turn import PendingConfirmation
from retail_agent.cli.rendering import render_confirmation_request, render_error


def printed(render: Callable[..., None], *arguments: object) -> str:
    console = Console(record=True, width=120)
    render(console, *arguments)
    return console.export_text()


def test_render_confirmation_request_title_with_brackets_shown_literally() -> None:
    pending = PendingConfirmation(call_id="c-1", hint="- Q3 [draft] revenue\n- Notes [/b] for Levi's", payload={})

    text = printed(render_confirmation_request, pending)

    assert "Q3 [draft] revenue" in text
    assert "Notes [/b] for Levi's" in text


def test_render_error_message_with_brackets_shown_literally() -> None:
    text = printed(render_error, "Field required [type=missing, input_value={}, input_type=dict]")

    assert "[type=missing, input_value={}, input_type=dict]" in text
