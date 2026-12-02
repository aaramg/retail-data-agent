"""Schema drift checks: the table models the agent relies on must match the live dataset.

If the data changes (a new column, a renamed one, a new status value), these tests fail before the prompt starts
describing data that no longer exists.
"""

import pytest
from google.cloud import bigquery

from retail_agent.domain.table_spec import TableSpec
from retail_agent.domain.thelook import THELOOK_CATALOG
from retail_agent.infra.bigquery_schema_reader import BigQuerySchemaReader

pytestmark = pytest.mark.integration

SPECS = {spec.name: spec for spec in THELOOK_CATALOG.table_specs}


@pytest.mark.parametrize("spec", SPECS.values(), ids=SPECS.keys())
def test_table_model_columns_and_types_match_bigquery(bigquery_client: bigquery.Client, spec: TableSpec) -> None:
    live_schemas = BigQuerySchemaReader(bigquery_client).read(THELOOK_CATALOG)
    live = next(schema for schema in live_schemas if schema.name == spec.name)

    assert {column.name: column.data_type for column in live.columns} == {
        column.name: column.sql_type for column in spec.columns
    }


ENUM_COLUMNS = [
    (spec.name, column.name, column.allowed_values)
    for spec in THELOOK_CATALOG.table_specs
    for column in spec.columns
    if column.allowed_values
]


@pytest.mark.parametrize(("table", "column", "allowed"), ENUM_COLUMNS, ids=[f"{t}.{c}" for t, c, _ in ENUM_COLUMNS])
def test_table_model_allowed_values_cover_bigquery(
    bigquery_client: bigquery.Client, table: str, column: str, allowed: tuple[str, ...]
) -> None:
    """Every live value must be listed, or the model would not know it exists. A listed value may be missing on a
    given day: the dataset is regenerated daily, and rare values (single rows such as "España") come and go."""
    sql = f"SELECT DISTINCT {column} AS value FROM `{THELOOK_CATALOG.qualified_name(table)}` WHERE {column} IS NOT NULL"

    live = {row.value for row in bigquery_client.query(sql).result()}

    assert live <= set(allowed)
