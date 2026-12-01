from datetime import datetime
from typing import Annotated, Literal

import pytest
from pydantic import Field

from retail_agent.domain.table_spec import PII, SqlType, TableModel, table_spec
from retail_agent.domain.thelook import THELOOK_CATALOG


class Shipments(TableModel):
    """One row per shipment."""

    table_name = "shipments"

    id: int = Field(description="Primary key.")
    carrier: Literal["DHL", "UPS"] = Field(description="Carrier.")
    weight_kg: float = Field(description="Weight.")
    shipped_at: datetime | None = Field(description="When it left; NULL if pending.")
    recipient_name: Annotated[str, PII] = Field(description="Personal data.")
    route: Annotated[str, SqlType("GEOGRAPHY")] = Field(description="Route line.")


def test_table_spec_docstring_becomes_table_description() -> None:
    assert table_spec(Shipments).description == "One row per shipment."


def test_table_spec_python_types_map_to_warehouse_types() -> None:
    types = {column.name: column.sql_type for column in table_spec(Shipments).columns}

    assert types == {
        "id": "INTEGER",
        "carrier": "STRING",
        "weight_kg": "FLOAT",
        "shipped_at": "TIMESTAMP",
        "recipient_name": "STRING",
        "route": "GEOGRAPHY",
    }


def test_table_spec_literal_becomes_allowed_values() -> None:
    carrier = next(column for column in table_spec(Shipments).columns if column.name == "carrier")

    assert carrier.allowed_values == ("DHL", "UPS")


def test_table_spec_pii_marker_hides_column_from_visible_columns() -> None:
    visible = [column.name for column in table_spec(Shipments).visible_columns()]

    assert "recipient_name" not in visible
    assert "id" in visible


def test_table_spec_column_without_description_rejected() -> None:
    class Undocumented(TableModel):
        table_name = "undocumented"

        id: int

    with pytest.raises(ValueError, match="needs a description"):
        table_spec(Undocumented)


def test_thelook_catalog_pii_columns_derived_from_models() -> None:
    assert THELOOK_CATALOG.pii_columns == {
        "first_name",
        "last_name",
        "email",
        "street_address",
        "postal_code",
        "latitude",
        "longitude",
        "user_geom",
    }
