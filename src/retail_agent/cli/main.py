"""Entry points: `retail-agent chat --user <id>` opens the chat; `retail-agent stats` summarizes agent metrics;
`retail-agent trace [invocation id]` shows one turn's messages and spans (the latest turn by default).

This is the outermost boundary, so it is where unexpected errors are caught and logged: a failed turn is reported
and the chat continues.
"""

import argparse
import asyncio
import logging
import sys
from pathlib import Path

from dishka import Container
from dotenv import load_dotenv
from prompt_toolkit import PromptSession
from pydantic import ValidationError
from rich.console import Console

from retail_agent.agent.chat import AnalystChat, ChatSession
from retail_agent.agent.inspection import TurnInspector
from retail_agent.agent.turn import ConfirmationDecision, TurnResult
from retail_agent.cli.rendering import (
    render_confirmation_request,
    render_error,
    render_inspection,
    render_stats,
    render_turn,
    render_welcome,
)
from retail_agent.config import Settings
from retail_agent.domain.turn_metrics import MetricsStore, summarize
from retail_agent.domain.user_directory import UnknownUserError
from retail_agent.wiring import build_container

logger = logging.getLogger(__name__)

EXIT_COMMANDS = frozenset({"exit", "quit"})
APPROVAL_WORDS = frozenset({"yes", "y"})


def main() -> None:
    arguments = parse_arguments(sys.argv[1:])
    console = Console()
    load_dotenv()
    try:
        settings = Settings()
    except ValidationError as error:
        render_error(console, f"Configuration is incomplete; see .env.example.\n{error}")
        sys.exit(2)
    configure_logging(settings.data_dir)
    container = build_container(settings)
    try:
        if arguments.command == "chat":
            asyncio.run(run_chat(container, arguments.user, console))
        elif arguments.command == "stats":
            show_stats(container, arguments.last, console)
        else:
            asyncio.run(show_trace(container, arguments.invocation_id, arguments.content, console))
    except KeyboardInterrupt:
        console.print()
    finally:
        container.close()


def parse_arguments(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="retail-agent", description="Retail data analyst.")
    commands = parser.add_subparsers(dest="command", required=True)
    chat = commands.add_parser("chat", help="Chat with the analyst.")
    chat.add_argument("--user", required=True, help="Profile id from config/users.toml, e.g. 'ceo'.")
    stats = commands.add_parser("stats", help="Summarize agent metrics over recent turns.")
    stats.add_argument("--last", type=int, default=50, help="How many recent turns to include (default 50).")
    trace = commands.add_parser("trace", help="Show one turn's messages and spans.")
    trace.add_argument("invocation_id", nargs="?", help="Invocation id from 'stats'; the latest turn if omitted.")
    trace.add_argument(
        "--content", action="store_true", help="Also show prompts, model output and SQL (needs AGENT_TRACE_CONTENT)."
    )
    return parser.parse_args(argv)


def show_stats(container: Container, last: int, console: Console) -> None:
    recent = container.get(MetricsStore).recent(limit=last)
    render_stats(console, summarize(recent), recent[:10])


async def show_trace(container: Container, invocation_id: str | None, show_content: bool, console: Console) -> None:
    try:
        inspection = await container.get(TurnInspector).inspect(invocation_id)
    except LookupError as error:
        render_error(console, str(error))
        return
    render_inspection(console, inspection, show_content)


def configure_logging(data_dir: Path) -> None:
    """Plain-text log file for the prototype; production ships structured JSON logs to Cloud Logging.

    See docs/HLD.md section 8, item 12.
    """
    data_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        filename=data_dir / "agent.log",
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )


async def run_chat(container: Container, user_id: str, console: Console) -> None:
    try:
        session = await container.get(AnalystChat).open(user_id)
    except UnknownUserError as error:
        render_error(console, str(error))
        return
    except Exception:
        logger.exception("Startup failed")
        render_error(
            console, "Could not start: check GOOGLE_CLOUD_PROJECT and BigQuery credentials (see .data/agent.log)."
        )
        return
    render_welcome(console, session.profile.display_name)
    await converse(session, console)


async def converse(session: ChatSession, console: Console) -> None:
    prompt: PromptSession[str] = PromptSession()
    while True:
        try:
            text = (await prompt.prompt_async("you > ")).strip()
        except (EOFError, KeyboardInterrupt):
            return
        if text.lower() in EXIT_COMMANDS:
            return
        if text:
            await answer(session, text, prompt, console)


async def answer(session: ChatSession, text: str, prompt: PromptSession[str], console: Console) -> None:
    try:
        with console.status("Analyzing…"):
            result = await session.ask(text)
        render_turn(console, result)
        while result.pending_confirmations:
            result = await settle_confirmations(session, result, prompt, console)
    except Exception:
        logger.exception("Turn failed")
        render_error(console, "Something went wrong with that question. Details are in .data/agent.log.")


async def settle_confirmations(
    session: ChatSession, result: TurnResult, prompt: PromptSession[str], console: Console
) -> TurnResult:
    """Human-in-the-loop: show exactly what will happen, and continue only on an explicit yes, asked per request."""
    decisions: list[ConfirmationDecision] = []
    for pending in result.pending_confirmations:
        render_confirmation_request(console, pending)
        decisions.append(ConfirmationDecision(pending=pending, approved=await read_approval(prompt)))
    with console.status("Continuing…"):
        resumed = await session.decide(tuple(decisions))
    render_turn(console, resumed)
    return resumed


async def read_approval(prompt: PromptSession[str]) -> bool:
    """Only an explicit yes approves; any other answer, Ctrl-C or Ctrl-D cancels."""
    try:
        decision = await prompt.prompt_async("Type 'yes' to confirm, anything else cancels > ")
    except (EOFError, KeyboardInterrupt):
        return False
    return decision.strip().lower() in APPROVAL_WORDS
