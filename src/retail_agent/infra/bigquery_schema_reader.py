"""Reads catalog table schemas from BigQuery metadata. Metadata calls are free and scan no data."""

from google.cloud import bigquery

from retail_agent.domain.catalog import DataCatalog
from retail_agent.domain.table_schema import ColumnSchema, SchemaReader, TableSchema
from retail_agent.infra.bigquery_warehouse import translate_bigquery_errors


class BigQuerySchemaReader(SchemaReader):
    def __init__(self, client: bigquery.Client) -> None:
        self._client = client

    def read(self, catalog: DataCatalog) -> tuple[TableSchema, ...]:
        return tuple(self._read_table(catalog, table) for table in sorted(catalog.tables))

    def _read_table(self, catalog: DataCatalog, table: str) -> TableSchema:
        with translate_bigquery_errors():
            metadata = self._client.get_table(catalog.qualified_name(table))
        columns = tuple(ColumnSchema(name=field.name, data_type=field.field_type) for field in metadata.schema)
        return TableSchema(name=table, columns=columns)
