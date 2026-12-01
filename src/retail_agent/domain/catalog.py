"""What the agent may query: the dataset, its tables, personal-data columns and per-brand scoped views."""

from pydantic import BaseModel, ConfigDict, model_validator

from retail_agent.domain.table_spec import TableSpec

BRANDS_PLACEHOLDER = "{brands}"


class ScopedView(BaseModel):
    """A SELECT that returns only the rows of `table` a brand-restricted user may see.

    `select_template` contains `{brands}`, which is replaced by a list of escaped string literals.
    """

    model_config = ConfigDict(frozen=True)

    table: str
    select_template: str

    @model_validator(mode="after")
    def _requires_brands_placeholder(self) -> "ScopedView":
        if BRANDS_PLACEHOLDER not in self.select_template:
            raise ValueError(f"scoped view for {self.table!r} must contain {BRANDS_PLACEHOLDER}")
        return self


class DataCatalog(BaseModel):
    model_config = ConfigDict(frozen=True)

    project: str
    dataset: str
    table_specs: tuple[TableSpec, ...]
    scoped_views: tuple[ScopedView, ...]
    notes: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _every_table_has_exactly_one_scoped_view(self) -> "DataCatalog":
        view_tables = [view.table for view in self.scoped_views]
        if sorted(view_tables) != sorted(self.tables):
            raise ValueError("every table needs exactly one scoped view, or brand scoping could be bypassed")
        return self

    @property
    def tables(self) -> frozenset[str]:
        return frozenset(spec.name for spec in self.table_specs)

    @property
    def pii_columns(self) -> frozenset[str]:
        return frozenset(column.name for spec in self.table_specs for column in spec.columns if column.is_pii)

    def qualified_name(self, table: str) -> str:
        return f"{self.project}.{self.dataset}.{table}"

    def scoped_view_for(self, table: str) -> ScopedView:
        return next(view for view in self.scoped_views if view.table == table)

    def is_pii_column(self, column: str) -> bool:
        return column.lower() in self.pii_columns
