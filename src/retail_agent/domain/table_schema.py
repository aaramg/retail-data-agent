"""Table structure as the warehouse reports it. Used to check that the table models still match the data."""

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


class SchemaReader(ABC):
    @abstractmethod
    def read(self, catalog: DataCatalog) -> tuple[TableSchema, ...]:
        """Schemas of every catalog table, in a stable order."""
