"""Table structure as the agent sees it, with personal-data columns already removed."""

from abc import ABC, abstractmethod

from pydantic import BaseModel, ConfigDict

from retail_agent.domain.catalog import DataCatalog


class ColumnSchema(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    data_type: str


class TableSchema(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    columns: tuple[ColumnSchema, ...]

    def without_pii(self, catalog: DataCatalog) -> "TableSchema":
        visible = tuple(column for column in self.columns if not catalog.is_pii_column(column.name))
        return self.model_copy(update={"columns": visible})


class SchemaReader(ABC):
    @abstractmethod
    def read(self, catalog: DataCatalog) -> tuple[TableSchema, ...]:
        """Schemas of every catalog table, in a stable order."""
