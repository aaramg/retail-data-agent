"""Tabular query results as plain domain values, independent of BigQuery or pandas types."""

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, model_validator

CellValue = str | int | float | bool | Decimal | date | datetime | None


class QueryResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    columns: tuple[str, ...]
    rows: tuple[tuple[CellValue, ...], ...]
    truncated: bool = False

    @model_validator(mode="after")
    def _rows_match_columns(self) -> "QueryResult":
        if any(len(row) != len(self.columns) for row in self.rows):
            raise ValueError("every row must have one value per column")
        return self
