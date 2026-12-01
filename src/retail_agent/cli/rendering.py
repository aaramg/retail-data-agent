"""How the chat looks in the terminal. Presentation only."""

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel

from retail_agent.agent.turn import PendingConfirmation, StopReason, TurnResult


def render_welcome(console: Console, display_name: str) -> None:
    console.print(f"[bold]Retail data agent[/bold] · signed in as [cyan]{display_name}[/cyan]")
    console.print("[dim]Ask about sales, products or customers. Type 'exit' to leave.[/dim]\n")


def render_turn(console: Console, result: TurnResult) -> None:
    if result.answer:
        style = "" if result.stop_reason in (StopReason.ANSWERED, StopReason.AWAITING_CONFIRMATION) else "yellow"
        console.print(Markdown(result.answer), style=style)
    console.print(f"[dim]{describe_cost(result)}[/dim]\n")


def render_confirmation_request(console: Console, pending: PendingConfirmation) -> None:
    console.print(Panel(pending.hint, title="Confirmation required", border_style="yellow"))


def describe_cost(result: TurnResult) -> str:
    models = ", ".join(result.models) or "no model"
    tokens = f"{result.input_tokens:,} input tokens ({result.cached_tokens:,} cached)"
    return f"{result.llm_calls} LLM calls · {result.queries} queries · {tokens} · {result.seconds} s · {models}"


def render_error(console: Console, message: str) -> None:
    console.print(f"[red]{message}[/red]")
