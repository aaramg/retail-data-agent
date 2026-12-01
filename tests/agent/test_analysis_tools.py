import asyncio
from datetime import date
from decimal import Decimal

import pytest

from retail_agent.agent.analysis_tools import EMPTY_RESULT_NOTE, execute_query, to_json_value
from retail_agent.agent.tool_retry_plugin import ToolResultRetryPlugin
from retail_agent.domain.query_result import CellValue, QueryResult
from retail_agent.domain.query_service import QueryLimits, QueryService
from retail_agent.domain.result_sanitizer import ResultSanitizer
from retail_agent.domain.sql_policy import ApprovedQuery, SqlPolicy
from retail_agent.domain.thelook import THELOOK_CATALOG
from retail_agent.domain.user_scope import UserScope
from retail_agent.domain.warehouse import InvalidQueryError, Warehouse, WarehouseUnavailableError

CEO = UserScope.unrestricted("ceo")


class ScriptedWarehouse(Warehouse):
    def __init__(self, outcome: QueryResult | Exception) -> None:
        self._outcome = outcome

    def estimate_scan_bytes(self, query: ApprovedQuery) -> int:
        return len(query.sql)

    def run(self, query: ApprovedQuery, max_rows: int) -> QueryResult:
        if isinstance(self._outcome, Exception):
            raise self._outcome
        return self._outcome


def service_with(outcome: QueryResult | Exception) -> QueryService:
    limits = QueryLimits(max_scan_bytes=1_000_000, max_rows=50)
    return QueryService(
        SqlPolicy(THELOOK_CATALOG), ScriptedWarehouse(outcome), ResultSanitizer(THELOOK_CATALOG), limits
    )


def test_execute_query_success_returns_json_ready_rows() -> None:
    result = QueryResult(columns=("day", "revenue"), rows=((date(2026, 11, 1), Decimal("12.5")),))

    payload = execute_query(service_with(result), "SELECT 1 FROM orders", CEO)

    assert payload == {
        "status": "ok",
        "columns": ["day", "revenue"],
        "rows": [["2026-11-01", 12.5]],
        "row_count": 1,
        "truncated": False,
    }


def test_execute_query_empty_result_carries_a_note_to_check_filters() -> None:
    payload = execute_query(service_with(QueryResult(columns=("n",), rows=())), "SELECT 1 FROM orders", CEO)

    assert payload["status"] == "ok"
    assert payload["note"] == EMPTY_RESULT_NOTE


def test_execute_query_policy_violation_returns_rejected_with_message() -> None:
    payload = execute_query(service_with(QueryResult(columns=(), rows=())), "DELETE FROM orders WHERE TRUE", CEO)

    assert payload["status"] == "rejected"
    assert payload["reason"] == "not_read_only"
    assert "SELECT" in payload["message"]


def test_execute_query_warehouse_query_error_returns_invalid() -> None:
    payload = execute_query(service_with(InvalidQueryError("Unrecognized name: x")), "SELECT x FROM orders", CEO)

    assert payload == {"status": "invalid", "message": "Unrecognized name: x"}


def test_execute_query_warehouse_outage_returns_unavailable() -> None:
    payload = execute_query(service_with(WarehouseUnavailableError("503")), "SELECT 1 FROM orders", CEO)

    assert payload["status"] == "unavailable"


@pytest.mark.parametrize(("value", "expected"), [(Decimal("1.5"), 1.5), (date(2026, 1, 2), "2026-01-02"), (3, 3)])
def test_to_json_value_domain_value_made_json_safe(value: CellValue, expected: object) -> None:
    assert to_json_value(value) == expected


@pytest.mark.parametrize(("status", "counts_as_failure"), [("rejected", True), ("invalid", True), ("ok", False)])
def test_tool_result_retry_plugin_correctable_statuses_count_as_failures(status: str, counts_as_failure: bool) -> None:
    plugin = ToolResultRetryPlugin(max_retries=2)

    error = asyncio.run(plugin.extract_error_from_result(result={"status": status}))

    assert (error is not None) is counts_as_failure
