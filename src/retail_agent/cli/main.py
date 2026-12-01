"""Entry point: `retail-agent --user <id>` opens an interactive chat with the analyst.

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
from retail_agent.agent.turn import TurnResult
from retail_agent.cli.rendering import render_confirmation_request, render_error, render_turn, render_welcome
from retail_agent.config import Settings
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
        asyncio.run(run_chat(container, arguments.user, console))
    finally:
        container.close()


def parse_arguments(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="retail-agent", description="Chat with the retail data analyst.")
    parser.add_argument("--user", required=True, help="Profile id from config/users.toml, e.g. 'ceo'.")
    return parser.parse_args(argv)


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
        while result.pending_confirmation is not None:
            result = await settle_confirmation(session, result, prompt, console)
    except Exception:
        logger.exception("Turn failed")
        render_error(console, "Something went wrong with that question. Details are in .data/agent.log.")


async def settle_confirmation(
    session: ChatSession, result: TurnResult, prompt: PromptSession[str], console: Console
) -> TurnResult:
    """Human-in-the-loop: show exactly what will happen, and continue only on an explicit yes."""
    pending = result.pending_confirmation
    if pending is None:
        return result
    render_confirmation_request(console, pending)
    decision = (await prompt.prompt_async("Type 'yes' to confirm, anything else cancels > ")).strip().lower()
    with console.status("Continuing…"):
        resumed = await session.decide(pending, approved=decision in APPROVAL_WORDS)
    render_turn(console, resumed)
    return resumed
