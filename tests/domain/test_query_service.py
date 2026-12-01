import pytest

from retail_agent.domain.query_rejection import QueryRejectedError, RejectionReason
from retail_agent.domain.query_result import QueryResult
from retail_agent.domain.query_service import QueryLimits, QueryService
from retail_agent.domain.result_sanitizer import REDACTED, ResultSanitizer
from retail_agent.domain.sql_policy import ApprovedQuery, SqlPolicy
from retail_agent.domain.thelook import THELOOK_CATALOG
from retail_agent.domain.user_scope import UserScope
from retail_agent.domain.warehouse import Warehouse

CEO = UserScope.unrestricted("ceo")
LIMITS = QueryLimits(max_scan_bytes=1_000_000, max_rows=100)


class FakeWarehouse(Warehouse):
    def __init__(self, scan_bytes: int, result: QueryResult) -> None:
        self.scan_bytes = scan_bytes
        self.result = result
        self.estimated: list[str] = []
        self.ran: list[str] = []
        self.row_limits: list[int] = []

    def estimate_scan_bytes(self, query: ApprovedQuery) -> int:
        self.estimated.append(query.sql)
        return self.scan_bytes

    def run(self, query: ApprovedQuery, max_rows: int) -> QueryResult:
        self.ran.append(query.sql)
        self.row_limits.append(max_rows)
        return self.result


def make_service(warehouse: FakeWarehouse) -> QueryService:
    return QueryService(SqlPolicy(THELOOK_CATALOG), warehouse, ResultSanitizer(THELOOK_CATALOG), LIMITS)


def test_query_service_valid_query_runs_and_returns_result() -> None:
    warehouse = FakeWarehouse(scan_bytes=500, result=QueryResult(columns=("n",), rows=((42,),)))

    sanitized = make_service(warehouse).execute("SELECT COUNT(*) AS n FROM orders", CEO)

    assert sanitized.result.rows == ((42,),)
    assert warehouse.row_limits == [LIMITS.max_rows]


def test_query_service_policy_violation_never_reaches_warehouse() -> None:
    warehouse = FakeWarehouse(scan_bytes=500, result=QueryResult(columns=(), rows=()))

    with pytest.raises(QueryRejectedError):
        make_service(warehouse).execute("SELECT email FROM users", CEO)

    assert warehouse.estimated == []
    assert warehouse.ran == []


def test_query_service_scan_over_budget_rejected_without_running() -> None:
    warehouse = FakeWarehouse(scan_bytes=LIMITS.max_scan_bytes + 1, result=QueryResult(columns=(), rows=()))

    with pytest.raises(QueryRejectedError) as rejected:
        make_service(warehouse).execute("SELECT * FROM order_items", CEO)

    assert rejected.value.reason is RejectionReason.SCAN_TOO_LARGE
    assert warehouse.ran == []


def test_query_service_result_sanitized_before_returning() -> None:
    leaked = QueryResult(columns=("user_id", "email"), rows=((7, "a@b.com"),), truncated=True)
    warehouse = FakeWarehouse(scan_bytes=500, result=leaked)

    sanitized = make_service(warehouse).execute("SELECT user_id FROM orders", CEO)

    assert sanitized.result.rows == ((7, REDACTED),)
    assert sanitized.result.truncated is True
    assert sanitized.redactions == 1
