"""BigQuery adapter for the `Warehouse` port.

Anti-corruption layer: BigQuery jobs, rows and exceptions are translated into domain values and domain errors here,
and nothing BigQuery-specific leaves this module. Rows are read directly, without pandas.
"""

import base64
import json
import logging
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from datetime import date, datetime, time
from decimal import Decimal

from google.api_core.exceptions import GoogleAPICallError, RetryError
from google.cloud import bigquery
from requests.exceptions import RequestException

from retail_agent.domain.query_result import CellValue, QueryResult
from retail_agent.domain.sql_policy import ApprovedQuery
from retail_agent.domain.warehouse import InvalidQueryError, Warehouse, WarehouseUnavailableError

logger = logging.getLogger(__name__)

_QUERY_ERROR_CODES = frozenset({400, 404})


class BigQueryWarehouse(Warehouse):
    def __init__(
        self,
        client: bigquery.Client,
        max_bytes_billed: int,
        timeout_seconds: float,
        labels: Mapping[str, str],
    ) -> None:
        self._client = client
        self._max_bytes_billed = max_bytes_billed
        self._timeout_seconds = timeout_seconds
        self._labels = dict(labels)

    def estimate_scan_bytes(self, query: ApprovedQuery) -> int:
        with translate_bigquery_errors():
            job = self._client.query(query.sql, job_config=self._job_config(dry_run=True))
        scan_bytes = job.total_bytes_processed or 0
        logger.debug("BigQuery dry run: %d bytes", scan_bytes)
        return scan_bytes

    def run(self, query: ApprovedQuery, max_rows: int) -> QueryResult:
        with translate_bigquery_errors():
            job = self._client.query(query.sql, job_config=self._job_config(dry_run=False))
            rows = job.result(max_results=max_rows + 1, timeout=self._timeout_seconds)
            result = to_query_result([field.name for field in rows.schema], (row.values() for row in rows), max_rows)
        logger.info(
            "BigQuery job %s: %d rows%s, %d bytes billed",
            job.job_id,
            len(result.rows),
            " (truncated)" if result.truncated else "",
            job.total_bytes_billed or 0,
        )
        return result

    def _job_config(self, *, dry_run: bool) -> bigquery.QueryJobConfig:
        return bigquery.QueryJobConfig(
            dry_run=dry_run,
            use_query_cache=not dry_run,
            maximum_bytes_billed=self._max_bytes_billed,
            job_timeout_ms=int(self._timeout_seconds * 1000),
            labels=self._labels,
        )


@contextmanager
def translate_bigquery_errors() -> Iterator[None]:
    try:
        yield
    except GoogleAPICallError as error:
        if error.code in _QUERY_ERROR_CODES:
            raise InvalidQueryError(query_error_message(error)) from error
        logger.warning("BigQuery unavailable (%s): %s", error.code, error.message)
        raise WarehouseUnavailableError(f"BigQuery is unavailable ({error.code}): {error.message}") from error
    except TimeoutError as error:
        logger.warning("BigQuery query timed out")
        raise WarehouseUnavailableError("BigQuery did not answer in time") from error
    except (RetryError, RequestException) as error:
        logger.warning("BigQuery unreachable: %s", error)
        raise WarehouseUnavailableError("BigQuery could not be reached") from error


def query_error_message(error: GoogleAPICallError) -> str:
    """BigQuery's own explanation, without the request URL (which names our project and costs tokens)."""
    details = [str(item["message"]) for item in error.errors if isinstance(item, dict) and item.get("message")]
    return "; ".join(details) or error.message


def to_query_result(columns: list[str], raw_rows: Iterable[Iterable[object]], max_rows: int) -> QueryResult:
    rows = [tuple(to_cell_value(value) for value in raw_row) for raw_row in raw_rows]
    return QueryResult(columns=tuple(columns), rows=tuple(rows[:max_rows]), truncated=len(rows) > max_rows)


def to_cell_value(value: object) -> CellValue:
    if value is None or isinstance(value, str | int | float | bool | Decimal | date | datetime):
        return value
    if isinstance(value, time):
        return value.isoformat()
    if isinstance(value, bytes):
        return base64.b64encode(value).decode("ascii")
    if isinstance(value, list | dict):
        return json.dumps(value, default=str, sort_keys=True)
    return str(value)
