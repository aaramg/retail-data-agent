"""The tool the model uses to query data. Thin: every decision is made by the domain's QueryService."""

import asyncio
import logging
from datetime import date
from decimal import Decimal
from typing import Any

from google.adk.tools.tool_context import ToolContext

from retail_agent.agent.session_state import read_user_scope, record_query
from retail_agent.domain.query_rejection import QueryRejectedError
from retail_agent.domain.query_result import CellValue
from retail_agent.domain.query_service import QueryService
from retail_agent.domain.user_scope import UserScope
from retail_agent.domain.warehouse import InvalidQueryError, WarehouseUnavailableError

logger = logging.getLogger(__name__)

RETRYABLE_STATUSES = frozenset({"rejected", "invalid"})
EMPTY_RESULT_NOTE = (
    "The query returned no rows. Before concluding there is no data, check the filters: date range, exact spelling "
    "and case of values, and status conditions. An empty result can also be the correct answer."
)


class AnalysisTools:
    def __init__(self, query_service: QueryService) -> None:
        self._query_service = query_service

    async def run_query(self, sql: str, tool_context: ToolContext) -> dict[str, Any]:
        """Runs one read-only BigQuery Standard SQL query over the retailer's tables and returns the result rows.

        Use it for every number you report. Write fully qualified table names, aggregate in SQL and select only
        the columns you need. For several independent numbers, call it several times in one turn. It cannot
        change data: anything other than a single SELECT is rejected.

        Args:
            sql: One BigQuery Standard SQL SELECT statement, e.g. "SELECT DATE_TRUNC(DATE(shipped_at), WEEK) AS
                week, AVG(DATE_DIFF(DATE(delivered_at), DATE(shipped_at), DAY)) AS avg_transit_days FROM
                `bigquery-public-data.thelook_ecommerce.orders` WHERE DATE(shipped_at) BETWEEN '2024-01-01' AND
                '2024-03-31' GROUP BY week".

        Returns:
            status "ok" with columns, rows, row_count and truncated (plus a note when no rows came back); status
            "rejected" or "invalid" with a message that says what to fix; or status "unavailable" when the data
            source cannot be reached.
        """
        scope = read_user_scope(tool_context.state)
        payload = await asyncio.to_thread(execute_query, self._query_service, sql, scope)
        if payload["status"] == "ok":
            call_id = tool_context.function_call_id or sql
            record_query(tool_context.state, tool_context.invocation_id, call_id, user_text(tool_context), sql)
        return payload


def execute_query(query_service: QueryService, sql: str, scope: UserScope) -> dict[str, Any]:
    try:
        sanitized = query_service.execute(sql, scope)
    except QueryRejectedError as rejection:
        logger.info("Query rejected (%s) for user %s: %s | SQL: %s", rejection.reason, scope.user_id, rejection, sql)
        return {"status": "rejected", "reason": rejection.reason.value, "message": rejection.message}
    except InvalidQueryError as error:
        logger.info("Query invalid for user %s: %s | SQL: %s", scope.user_id, error, sql)
        return {"status": "invalid", "message": str(error)}
    except WarehouseUnavailableError as error:
        logger.warning("Warehouse unavailable for user %s: %s", scope.user_id, error)
        return {"status": "unavailable", "message": "The data source is temporarily unavailable."}
    result = sanitized.result
    payload: dict[str, Any] = {
        "status": "ok",
        "columns": list(result.columns),
        "rows": [[to_json_value(value) for value in row] for row in result.rows],
        "row_count": len(result.rows),
        "truncated": result.truncated,
    }
    if not result.rows:
        payload["note"] = EMPTY_RESULT_NOTE
    if sanitized.redactions:
        logger.warning("Sanitizer redacted %d cells for user %s: SQL policy gap", sanitized.redactions, scope.user_id)
        payload["redacted_cells"] = sanitized.redactions
    return payload


def to_json_value(value: CellValue) -> str | int | float | bool | None:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, date):
        return value.isoformat()
    return value


def user_text(tool_context: ToolContext) -> str:
    content = tool_context.user_content
    if content is None or not content.parts:
        return ""
    return " ".join(part.text for part in content.parts if part.text)
