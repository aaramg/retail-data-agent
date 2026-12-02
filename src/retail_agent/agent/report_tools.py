"""Tools for the saved-reports library. Deleting is a human-in-the-loop action: the tool pauses the run, the user
sees the exact list of reports, and only an explicit yes deletes exactly that list."""

import asyncio
import logging
from typing import Any, Literal

from google.adk.tools.tool_context import ToolContext

from retail_agent.agent.session_state import read_recent_analysis, read_user_scope
from retail_agent.domain.report_library import Report, ReportLibrary

logger = logging.getLogger(__name__)

DECLINED = {
    "status": "declined_by_user",
    "message": "The user chose not to delete these reports. This is their decision, not an error: do not retry the "
    "deletion or ask again; acknowledge it and continue with the conversation.",
}


class ReportTools:
    def __init__(self, library: ReportLibrary) -> None:
        self._library = library

    async def save_report(self, title: str, content: str, tool_context: ToolContext) -> dict[str, Any]:
        """Saves a report to the user's private report library.

        Call it only when the user explicitly asks to save or create a saved report. The SQL behind the report is
        attached automatically from the latest analysis.

        Args:
            title: Short title that names the subject and period, e.g. "Return rate by month, 2025".
            content: The full report in Markdown, exactly as shown to the user.

        Returns:
            status "saved" with report_id and title.
        """
        owner_id = read_user_scope(tool_context.state).user_id
        question, sql = read_recent_analysis(tool_context.state)
        report = self._library.draft(owner_id, tool_context.session.id, title, question, sql, content)
        await asyncio.to_thread(self._library.save, report)
        logger.info("Report %s saved for user %s", report.report_id, owner_id)
        return {"status": "saved", "report_id": report.report_id, "title": report.title}

    async def list_reports(self, tool_context: ToolContext) -> dict[str, Any]:
        """Lists the reports in the user's private library, newest first.

        Use it when the user asks what reports they have. It returns titles and dates, not report content.

        Returns:
            status "ok" with a list of reports (report_id, title, created_at, from_this_conversation).
        """
        owner_id = read_user_scope(tool_context.state).user_id
        reports = await asyncio.to_thread(self._library.list, owner_id)
        return {"status": "ok", "reports": [describe(report, tool_context.session.id) for report in reports]}

    async def delete_reports(
        self, mentioning: str, conversation: Literal["current", "any"], tool_context: ToolContext
    ) -> dict[str, Any]:
        """Permanently deletes reports from the user's library, after the user confirms the exact list.

        Use it when the user asks to delete reports. The system shows the user the matching reports and asks for
        confirmation; nothing is deleted until they agree, so never say reports were deleted unless this tool
        returns status "deleted".

        Args:
            mentioning: Text the reports must mention in their title, question or content, e.g. a brand or
                category name. Use "" to match every report.
            conversation: "current" for reports saved in this conversation only, "any" for all of the user's
                reports.

        Returns:
            status "nothing_to_delete"; "awaiting_confirmation" with the matching titles; "declined_by_user" when
            the user said no, which is their decision and not an error, so do not retry; or "deleted" with the
            number deleted.
        """
        owner_id = read_user_scope(tool_context.state).user_id
        confirmation = tool_context.tool_confirmation
        if confirmation is None:
            conversation_id = tool_context.session.id if conversation == "current" else None
            matches = await asyncio.to_thread(self._library.find, owner_id, mentioning, conversation_id)
            if not matches:
                return {"status": "nothing_to_delete"}
            tool_context.request_confirmation(
                hint=deletion_hint(matches), payload={"report_ids": [report.report_id for report in matches]}
            )
            return {"status": "awaiting_confirmation", "reports": [report.title for report in matches]}
        if not confirmation.confirmed:
            logger.info("Deletion declined by user %s", owner_id)
            return dict(DECLINED)
        report_ids = confirmed_report_ids(confirmation.payload)
        deleted = await asyncio.to_thread(self._library.delete, owner_id, report_ids)
        logger.info("User %s confirmed deletion: %d reports deleted (%s)", owner_id, deleted, sorted(report_ids))
        return {"status": "deleted", "deleted": deleted}


def describe(report: Report, current_conversation_id: str) -> dict[str, Any]:
    return {
        "report_id": report.report_id,
        "title": report.title,
        "created_at": report.created_at.isoformat(timespec="minutes"),
        "from_this_conversation": report.conversation_id == current_conversation_id,
    }


def deletion_hint(reports: tuple[Report, ...]) -> str:
    lines = [f"- {report.title} (saved {report.created_at:%Y-%m-%d %H:%M})" for report in reports]
    heading = "This report" if len(reports) == 1 else f"These {len(reports)} reports"
    return f"{heading} will be permanently deleted:\n" + "\n".join(lines)


def confirmed_report_ids(payload: object) -> frozenset[str]:
    if not isinstance(payload, dict) or not isinstance(payload.get("report_ids"), list):
        raise ValueError("confirmation payload must carry the report_ids that were shown to the user")
    return frozenset(str(report_id) for report_id in payload["report_ids"])
