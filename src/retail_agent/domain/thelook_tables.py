"""What the agent knows about each table of `bigquery-public-data.thelook_ecommerce`.

Descriptions are instructions to the model: what a column means and how to use it correctly. Allowed values come
from profiling the data; the drift test in tests/integration keeps them in sync with BigQuery. In production this
semantic layer lives in BigQuery column descriptions or Dataplex, owned by the data team (docs/HLD.md section 8,
item 14).
"""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field

from retail_agent.domain.table_spec import PII, SqlType, TableModel


class Orders(TableModel):
    """One row per customer order: the order header with its status and lifecycle timestamps. It holds no money
    and no products; those are in order_items."""

    table_name = "orders"

    order_id: int = Field(description="Primary key. Joins order_items.order_id.")
    user_id: int = Field(description="Customer who placed the order. Joins users.id.")
    status: Literal["Cancelled", "Complete", "Processing", "Returned", "Shipped"] = Field(
        description="Order-level status. Items in one order can have different statuses, so filter "
        "order_items.status, not this column, when computing revenue or return rates."
    )
    gender: Literal["F", "M"] = Field(description="Customer gender copied onto the order.")
    created_at: datetime = Field(description="When the order was placed, UTC. Use it for orders placed in a period.")
    returned_at: datetime | None = Field(description="When the order was returned; NULL if it was not.")
    shipped_at: datetime | None = Field(description="When the order shipped; NULL if it has not shipped yet.")
    delivered_at: datetime | None = Field(description="When the order was delivered; NULL if not yet delivered.")
    num_of_item: int = Field(description="Number of items in the order.")


class OrderItems(TableModel):
    """One row per item sold. The table for revenue, units sold and item-level returns; join products for brand,
    category and cost."""

    table_name = "order_items"

    id: int = Field(description="Primary key of the sold item.")
    order_id: int = Field(description="Order the item belongs to. Joins orders.order_id.")
    user_id: int = Field(description="Customer who bought the item. Joins users.id.")
    product_id: int = Field(description="Product sold. Joins products.id.")
    inventory_item_id: int = Field(description="Internal stock-unit id. Not needed for sales analysis.")
    status: Literal["Cancelled", "Complete", "Processing", "Returned", "Shipped"] = Field(
        description="Item-level status. Use it for revenue and return rates."
    )
    created_at: datetime = Field(
        description="When the item was ordered, UTC. A few rows carry dates slightly in the future, so end every "
        "period at today at the latest."
    )
    shipped_at: datetime | None = Field(description="When the item shipped; NULL if it has not shipped yet.")
    delivered_at: datetime | None = Field(description="When the item was delivered; NULL if not yet delivered.")
    returned_at: datetime | None = Field(description="When the item was returned; NULL if it was not.")
    sale_price: float = Field(description="Price the customer paid for this item, in USD. Revenue is built from it.")


class Products(TableModel):
    """Product catalog, one row per product."""

    table_name = "products"

    id: int = Field(description="Primary key. Joins order_items.product_id.")
    cost: float = Field(description="What the product cost the company, in USD. Margin per item is sale_price - cost.")
    category: Literal[
        "Accessories",
        "Active",
        "Blazers & Jackets",
        "Clothing Sets",
        "Dresses",
        "Fashion Hoodies & Sweatshirts",
        "Intimates",
        "Jeans",
        "Jumpsuits & Rompers",
        "Leggings",
        "Maternity",
        "Outerwear & Coats",
        "Pants",
        "Pants & Capris",
        "Plus",
        "Shorts",
        "Skirts",
        "Sleep & Lounge",
        "Socks",
        "Socks & Hosiery",
        "Suits",
        "Suits & Sport Coats",
        "Sweaters",
        "Swim",
        "Tops & Tees",
        "Underwear",
    ] = Field(description="Product category.")
    name: str | None = Field(description="Product name, free text.")
    brand: str | None = Field(
        description="Brand name, matched exactly as stored. Thousands of distinct values; a few products have none."
    )
    retail_price: float = Field(
        description="List price in USD. What a customer actually paid is order_items.sale_price."
    )
    department: Literal["Men", "Women"] = Field(description="Department the product is sold in.")
    sku: str = Field(description="Stock-keeping unit code. An identifier, not useful for analysis.")
    distribution_center_id: int = Field(
        description="Warehouse that ships the product. Warehouse details are not available."
    )


class Users(TableModel):
    """Customers, one row per customer account. Personal columns exist but are never available to queries."""

    table_name = "users"

    id: int = Field(description="Primary key. Joins orders.user_id and order_items.user_id.")
    first_name: Annotated[str, PII] = Field(description="Personal data.")
    last_name: Annotated[str, PII] = Field(description="Personal data.")
    email: Annotated[str, PII] = Field(description="Personal data.")
    age: int = Field(description="Customer age in years. Use it only in aggregates or bands.")
    gender: Literal["F", "M"] = Field(description="Customer gender. Use it only in aggregates.")
    state: str = Field(description="State, province or region; the values depend on the country. Aggregates only.")
    street_address: Annotated[str, PII] = Field(description="Personal data.")
    postal_code: Annotated[str, PII] = Field(description="Personal data.")
    city: str = Field(description="City. Use it only in aggregates.")
    country: Literal[
        "Australia",
        "Austria",
        "Belgium",
        "Brasil",
        "China",
        "Colombia",
        "Deutschland",
        "España",
        "France",
        "Germany",
        "Japan",
        "Poland",
        "South Korea",
        "Spain",
        "United Kingdom",
        "United States",
    ] = Field(
        description="Country. Some countries are stored under two spellings (Spain and España, Germany and "
        "Deutschland), so include both spellings when filtering or grouping by such a country."
    )
    latitude: Annotated[float, PII] = Field(description="Personal data.")
    longitude: Annotated[float, PII] = Field(description="Personal data.")
    traffic_source: Literal["Display", "Email", "Facebook", "Organic", "Search"] = Field(
        description="Marketing channel through which the customer was acquired."
    )
    created_at: datetime = Field(description="When the customer account was created, UTC.")
    user_geom: Annotated[str, PII, SqlType("GEOGRAPHY")] = Field(description="Personal data.")


THELOOK_TABLE_MODELS: tuple[type[TableModel], ...] = (Orders, OrderItems, Products, Users)
