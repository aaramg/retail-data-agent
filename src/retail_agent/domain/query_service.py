"""Use case: run one model-written query for one user, safely and within budget.

Order matters: the policy approves and scopes the SQL, a dry run checks its cost, only then does it run, and the
result is sanitized before anyone (the model included) sees it.
"""

from pydantic import BaseModel, ConfigDict, PositiveInt

from retail_agent.domain.query_rejection import QueryRejectedError, RejectionReason
from retail_agent.domain.result_sanitizer import ResultSanitizer, SanitizedResult
from retail_agent.domain.sql_policy import ApprovedQuery, SqlPolicy
from retail_agent.domain.user_scope import UserScope
from retail_agent.domain.warehouse import Warehouse


class QueryLimits(BaseModel):
    model_config = ConfigDict(frozen=True)

    max_scan_bytes: PositiveInt
    max_rows: PositiveInt


class QueryService:
    def __init__(
        self, policy: SqlPolicy, warehouse: Warehouse, sanitizer: ResultSanitizer, limits: QueryLimits
    ) -> None:
        self._policy = policy
        self._warehouse = warehouse
        self._sanitizer = sanitizer
        self._limits = limits

    def execute(self, sql: str, scope: UserScope) -> SanitizedResult:
        approved = self._policy.approve(sql, scope)
        self._ensure_scan_within_budget(approved)
        result = self._warehouse.run(approved, max_rows=self._limits.max_rows)
        return self._sanitizer.sanitize(result)

    def _ensure_scan_within_budget(self, query: ApprovedQuery) -> None:
        scan_bytes = self._warehouse.estimate_scan_bytes(query)
        if scan_bytes > self._limits.max_scan_bytes:
            raise QueryRejectedError(
                RejectionReason.SCAN_TOO_LARGE,
                f"The query would scan {scan_bytes:,} bytes, above the {self._limits.max_scan_bytes:,} byte limit. "
                "Select fewer columns or filter on dates before joining.",
            )
