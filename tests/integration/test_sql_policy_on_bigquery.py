"""The SQL the policy produces must be valid BigQuery. Dry runs are free and read no data."""

import pytest
from google.cloud import bigquery

from retail_agent.domain.sql_policy import SqlPolicy
from retail_agent.domain.thelook import THELOOK_CATALOG
from retail_agent.domain.user_scope import UserScope

pytestmark = pytest.mark.integration

DATASET = "`bigquery-public-data.thelook_ecommerce`"
SCOPES = [
    UserScope.unrestricted("ceo"),
    UserScope.for_brands("manager", frozenset({"Levi's", "Carhartt"})),
]
QUERIES = [
    f"SELECT status, COUNT(*) AS orders FROM {DATASET}.orders GROUP BY status",
    (
        f"SELECT u.state, SUM(oi.sale_price) AS revenue FROM {DATASET}.order_items AS oi "
        f"JOIN {DATASET}.users AS u ON oi.user_id = u.id "
        f"JOIN {DATASET}.products AS p ON oi.product_id = p.id GROUP BY u.state"
    ),
    "SELECT category, COUNT(*) AS products FROM products GROUP BY category",
]


@pytest.mark.parametrize("scope", SCOPES, ids=["unrestricted", "brand-scoped"])
@pytest.mark.parametrize("sql", QUERIES, ids=["orders", "revenue-by-state", "unqualified-products"])
def test_sql_policy_approved_query_passes_bigquery_dry_run(
    bigquery_client: bigquery.Client, sql: str, scope: UserScope
) -> None:
    approved = SqlPolicy(THELOOK_CATALOG).approve(sql, scope)

    job = bigquery_client.query(approved.sql, job_config=bigquery.QueryJobConfig(dry_run=True))

    assert job.statement_type == "SELECT"


def scalar(client: bigquery.Client, sql: str, scope: UserScope) -> int:
    approved = SqlPolicy(THELOOK_CATALOG).approve(sql, scope)
    return int(next(iter(client.query(approved.sql).result()))[0])


def test_brand_scoped_orders_count_only_the_users_items(bigquery_client: bigquery.Client) -> None:
    """An order can hold items of several brands; its item count must not reveal the other brands' items."""
    scope = UserScope.for_brands("manager", frozenset({"Levi's"}))

    items_in_orders = scalar(bigquery_client, f"SELECT SUM(num_of_item) FROM {DATASET}.orders", scope)
    items = scalar(bigquery_client, f"SELECT COUNT(*) FROM {DATASET}.order_items", scope)

    assert items_in_orders == items
