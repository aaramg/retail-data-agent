"""How the chat looks in the terminal. Presentation only.

Text that comes from the user, the model or an error is escaped before it is printed: square brackets in it are
content, not Rich markup.
"""

from rich.console import Console
from rich.markdown import Markdown
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table

from retail_agent.agent.inspection import TurnInspection
from retail_agent.agent.turn import PendingConfirmation, StopReason, TurnResult
from retail_agent.domain.trace import TraceSpan
from retail_agent.domain.turn_metrics import MetricsSummary, TurnRecord


def render_welcome(console: Console, display_name: str) -> None:
    console.print(f"[bold]Retail data agent[/bold] · signed in as [cyan]{escape(display_name)}[/cyan]")
    console.print("[dim]Ask about sales, products or customers. Type 'exit' to leave.[/dim]\n")


def render_turn(console: Console, result: TurnResult) -> None:
    if result.answer:
        style = "" if result.stop_reason in (StopReason.ANSWERED, StopReason.AWAITING_CONFIRMATION) else "yellow"
        console.print(Markdown(result.answer), style=style)
    console.print(f"[dim]{describe_cost(result)}[/dim]\n")


def render_confirmation_request(console: Console, pending: PendingConfirmation) -> None:
    console.print(Panel(escape(pending.hint), title="Confirmation required", border_style="yellow"))


def describe_cost(result: TurnResult) -> str:
    models = ", ".join(result.models) or "no model"
    tokens = f"{result.input_tokens:,} input tokens ({result.cached_tokens:,} cached)"
    return f"{result.llm_calls} LLM calls · {result.queries} queries · {tokens} · {result.seconds} s · {models}"


def render_error(console: Console, message: str) -> None:
    console.print(f"[red]{escape(message)}[/red]")


def render_stats(console: Console, summary: MetricsSummary, recent: tuple[TurnRecord, ...]) -> None:
    overview = Table(title=f"Agent metrics over the last {summary.turns} turns", show_header=False)
    for label, value in stats_rows(summary):
        overview.add_row(label, value)
    console.print(overview)
    turns = Table(title="Recent turns")
    for column in ("when", "user", "question", "stop", "steps", "queries", "rej/inv", "s", "invocation"):
        turns.add_column(column)
    for turn in recent:
        turns.add_row(
            f"{turn.recorded_at:%m-%d %H:%M}",
            turn.user_id,
            escape(turn.question[:40]),
            turn.stop_reason,
            str(turn.steps),
            str(turn.queries),
            f"{turn.rejected_queries}/{turn.invalid_queries}",
            f"{turn.seconds:.1f}",
            turn.invocation_id,
        )
    console.print(turns)


def stats_rows(summary: MetricsSummary) -> list[tuple[str, str]]:
    stop_reasons = ", ".join(f"{reason} {count}" for reason, count in sorted(summary.stop_reasons.items()))
    return [
        ("Stop reasons", stop_reasons or "-"),
        ("Turns with SQL refused by the policy", str(summary.turns_with_rejected_sql)),
        ("Turns with SQL refused by BigQuery", str(summary.turns_with_invalid_sql)),
        ("Turns where the sanitizer redacted data (policy gap)", str(summary.turns_with_redactions)),
        ("Turns served by the fallback model", str(summary.turns_on_fallback_model)),
        ("Average steps per turn", f"{summary.average_steps}"),
        ("Latency p50 / p95", f"{summary.p50_seconds:.1f} s / {summary.p95_seconds:.1f} s"),
        ("Input tokens (cache hit ratio)", f"{summary.input_tokens:,} ({summary.cache_hit_ratio:.0%})"),
    ]


def render_inspection(console: Console, inspection: TurnInspection, show_content: bool = False) -> None:
    record = inspection.record
    console.print(
        Panel(
            f"{escape(record.question)}\n[dim]{record.user_id} · {record.stop_reason} · {record.steps} steps · "
            f"{record.queries} queries · {record.seconds:.1f} s · {', '.join(record.models)}[/dim]",
            title=f"Turn {record.invocation_id}",
        )
    )
    console.print("[bold]Messages[/bold]")
    for message in inspection.messages:
        style = MESSAGE_STYLES[message.kind]
        console.print(f"[{style}]{message.author:>8} {message.kind:<11}[/] {escape(message.text)}")
    console.print("\n[bold]Spans[/bold]")
    shown_once: set[str] = set()
    for depth, span in span_tree(inspection.spans):
        error = f"  [red]{escape(span.error)}[/red]" if span.error else ""
        console.print(f"{'  ' * depth}{escape(span.name)} [dim]{span.milliseconds} ms[/dim]{error}")
        if show_content:
            render_span_content(console, span, depth + 1, shown_once)
    if show_content and not any(span.content for span in inspection.spans):
        console.print("[dim]No content in these spans: set AGENT_TRACE_CONTENT=true and ask again.[/dim]")


def render_span_content(console: Console, span: TraceSpan, depth: int, shown_once: set[str]) -> None:
    """The system prompt and the first input repeat on every model call, so they are shown once per turn."""
    indent = "  " * depth
    for label, text in span.content.items():
        if label in SHOWN_ONCE:
            if label in shown_once:
                continue
            shown_once.add(label)
        body = text if label == "system prompt" else clip_content(text)
        console.print(f"{indent}[yellow]{label}:[/yellow] [dim]{escape(body)}[/dim]")


def clip_content(text: str) -> str:
    return text if len(text) <= MAX_CONTENT else text[:MAX_CONTENT] + "…"


MESSAGE_STYLES = {"thought": "dim italic", "text": "cyan", "tool_call": "magenta", "tool_result": "green"}
SHOWN_ONCE = frozenset({"system prompt", "input"})
MAX_CONTENT = 2_000


def span_tree(spans: tuple[TraceSpan, ...]) -> list[tuple[int, TraceSpan]]:
    known = {span.span_id for span in spans}
    children: dict[str | None, list[TraceSpan]] = {}
    for span in spans:
        parent = span.parent_span_id if span.parent_span_id in known else None
        children.setdefault(parent, []).append(span)
    ordered: list[tuple[int, TraceSpan]] = []

    def walk(parent: str | None, depth: int) -> None:
        for child in children.get(parent, []):
            ordered.append((depth, child))
            walk(child.span_id, depth + 1)

    walk(None, 0)
    return ordered
