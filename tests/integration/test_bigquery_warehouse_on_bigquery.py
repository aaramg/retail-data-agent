import pytest
from google.cloud import bigquery

from retail_agent.domain.sql_policy import SqlPolicy
from retail_agent.domain.thelook import THELOOK_CATALOG
from retail_agent.domain.user_scope import UserScope
from retail_agent.domain.warehouse import InvalidQueryError
from retail_agent.infra.bigquery_warehouse import BigQueryWarehouse

pytestmark = pytest.mark.integration

CEO = UserScope.unrestricted("ceo")
POLICY = SqlPolicy(THELOOK_CATALOG)


@pytest.fixture
def warehouse(bigquery_client: bigquery.Client) -> BigQueryWarehouse:
    return BigQueryWarehouse(
        bigquery_client, max_bytes_billed=1_000_000_000, timeout_seconds=60, labels={"app": "retail-data-agent-test"}
    )


def test_bigquery_warehouse_estimate_reports_scanned_bytes(warehouse: BigQueryWarehouse) -> None:
    query = POLICY.approve("SELECT status FROM orders", CEO)

    assert warehouse.estimate_scan_bytes(query) > 0


def test_bigquery_warehouse_run_returns_rows_and_flags_truncation(warehouse: BigQueryWarehouse) -> None:
    query = POLICY.approve("SELECT DISTINCT status FROM orders ORDER BY status", CEO)

    result = warehouse.run(query, max_rows=2)

    assert result.columns == ("status",)
    assert len(result.rows) == 2
    assert result.truncated is True


def test_bigquery_warehouse_unknown_column_raises_invalid_query(warehouse: BigQueryWarehouse) -> None:
    query = POLICY.approve("SELECT no_such_column FROM orders", CEO)

    with pytest.raises(InvalidQueryError, match="no_such_column"):
        warehouse.run(query, max_rows=10)
