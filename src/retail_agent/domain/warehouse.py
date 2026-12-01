"""Port to the data warehouse. The domain decides what may run; an adapter decides how it runs."""

from abc import ABC, abstractmethod

from retail_agent.domain.query_result import QueryResult
from retail_agent.domain.sql_policy import ApprovedQuery


class WarehouseError(Exception):
    """Base class for failures reported by a warehouse adapter."""


class InvalidQueryError(WarehouseError):
    """The warehouse refused the query (unknown column, type error, byte limit). The model can correct it."""


class WarehouseUnavailableError(WarehouseError):
    """The warehouse failed for reasons outside the query (outage, quota, timeout). Retrying later may succeed."""


class Warehouse(ABC):
    @abstractmethod
    def estimate_scan_bytes(self, query: ApprovedQuery) -> int:
        """Bytes the query would scan, without running it."""

    @abstractmethod
    def run(self, query: ApprovedQuery, max_rows: int) -> QueryResult:
        """Run the query and return at most `max_rows` rows, flagging truncation."""
