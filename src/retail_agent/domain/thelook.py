"""Catalog for `bigquery-public-data.thelook_ecommerce`, the dataset named in the brief.

Brand scoping semantics for a restricted user:
- `products`: only products of the user's brands.
- `order_items`: only line items of those products.
- `orders`: only orders that contain at least one of those line items.
- `users`: only customers who bought at least one of those products.
"""

from retail_agent.domain.catalog import DataCatalog, ScopedView

_DATASET = "`bigquery-public-data.thelook_ecommerce`"
_BRAND_ITEMS = (
    f"SELECT oi.order_id, oi.user_id FROM {_DATASET}.order_items AS oi "
    f"JOIN {_DATASET}.products AS p ON oi.product_id = p.id WHERE p.brand IN ({{brands}})"
)

THELOOK_CATALOG = DataCatalog(
    project="bigquery-public-data",
    dataset="thelook_ecommerce",
    tables=frozenset({"orders", "order_items", "products", "users"}),
    pii_columns=frozenset(
        {"first_name", "last_name", "email", "street_address", "postal_code", "latitude", "longitude", "user_geom"}
    ),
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
            select_template=(
                f"SELECT o.* FROM {_DATASET}.orders AS o "
                f"WHERE o.order_id IN (SELECT brand_items.order_id FROM ({_BRAND_ITEMS}) AS brand_items)"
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
        "Join keys: order_items.order_id = orders.order_id, order_items.product_id = products.id, "
        "order_items.user_id = users.id, orders.user_id = users.id.",
        "Money lives in order_items.sale_price (what the customer paid) and products.cost; orders has no amounts.",
        "orders.status and order_items.status take the values Complete, Shipped, Processing, Cancelled, Returned.",
        "Time columns (created_at, shipped_at, delivered_at, returned_at) are TIMESTAMP, and TIMESTAMP_SUB does not "
        "accept MONTH or YEAR. For calendar periods, compare DATE(column) with DATE values, e.g. "
        "DATE(created_at) >= DATE_SUB(DATE_TRUNC(CURRENT_DATE(), MONTH), INTERVAL 6 MONTH).",
        "BigQuery string literals do not accept '' as an escape. Quote a value containing an apostrophe with double "
        'quotes, e.g. p.brand = "Levi\'s".',
    ),
)
