"""Catalog for `bigquery-public-data.thelook_ecommerce`, the dataset named in the brief.

Brand scoping semantics for a restricted user:
- `products`: only products of the user's brands.
- `order_items`: only line items of those products.
- `orders`: only orders that contain at least one of those line items.
- `users`: only customers who bought at least one of those products.
"""

from retail_agent.domain.catalog import DataCatalog, ScopedView
from retail_agent.domain.table_spec import table_spec
from retail_agent.domain.thelook_tables import THELOOK_TABLE_MODELS

_DATASET = "`bigquery-public-data.thelook_ecommerce`"
_BRAND_ITEMS = (
    f"SELECT oi.order_id, oi.user_id FROM {_DATASET}.order_items AS oi "
    f"JOIN {_DATASET}.products AS p ON oi.product_id = p.id WHERE p.brand IN ({{brands}})"
)

THELOOK_CATALOG = DataCatalog(
    project="bigquery-public-data",
    dataset="thelook_ecommerce",
    table_specs=tuple(table_spec(model) for model in THELOOK_TABLE_MODELS),
    scoped_views=(
        ScopedView(
            table="products",
            select_template=f"SELECT p.* FROM {_DATASET}.products AS p WHERE p.brand IN ({{brands}})",
        ),
        ScopedView(
            table="order_items",
            select_template=(
                f"SELECT oi.* FROM {_DATASET}.order_items AS oi "
                f"JOIN {_DATASET}.products AS p ON oi.product_id = p.id WHERE p.brand IN ({{brands}})"
            ),
        ),
        ScopedView(
            table="orders",
            # An order can hold items of several brands: only the user's items are counted, so the order's item
            # count reveals nothing about other brands.
            select_template=(
                f"SELECT o.* REPLACE (brand_orders.items AS num_of_item) FROM {_DATASET}.orders AS o "
                f"JOIN (SELECT brand_items.order_id, COUNT(*) AS items FROM ({_BRAND_ITEMS}) AS brand_items "
                "GROUP BY brand_items.order_id) AS brand_orders ON brand_orders.order_id = o.order_id"
            ),
        ),
        ScopedView(
            table="users",
            select_template=(
                f"SELECT u.* FROM {_DATASET}.users AS u "
                f"WHERE u.id IN (SELECT brand_items.user_id FROM ({_BRAND_ITEMS}) AS brand_items)"
            ),
        ),
    ),
    notes=(
        "Time columns are TIMESTAMP. TIMESTAMP functions reject calendar units such as MONTH, QUARTER and YEAR, so "
        "convert with DATE(column) before any calendar arithmetic, truncation or comparison, and use DATE_* "
        "functions on the result.",
        "BigQuery string literals do not accept '' as an escape; quote a value that contains an apostrophe with "
        "double quotes.",
    ),
)
