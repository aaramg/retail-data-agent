"""Turns model-written SQL into a query that is safe to run for one user, or refuses it with a correctable reason.

The checks run on the parsed syntax tree, not on text, so formatting tricks cannot slip past them. Brand scoping
replaces every table with a filtered subquery: the model writes ordinary SQL and never sees or controls the filter.
Production adds the same boundary inside the warehouse (row-level and column-level security, docs/HLD.md section 8,
item 6), so a bug here is not the only line of defense.
"""

import sqlglot
from pydantic import BaseModel, ConfigDict
from sqlglot import exp
from sqlglot.errors import ParseError

from retail_agent.domain.catalog import BRANDS_PLACEHOLDER, DataCatalog
from retail_agent.domain.query_rejection import QueryRejectedError, RejectionReason
from retail_agent.domain.user_scope import UserScope

DIALECT = "bigquery"
USERS_TABLE = "users"

_WRITE_OR_SCRIPT_NODES: tuple[type[exp.Expression], ...] = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Merge,
    exp.Create,
    exp.Drop,
    exp.Alter,
    exp.TruncateTable,
    exp.Copy,
    exp.Grant,
    exp.Command,
    exp.Set,
    exp.Use,
)


class ApprovedQuery(BaseModel):
    model_config = ConfigDict(frozen=True)

    sql: str


class SqlPolicy:
    def __init__(self, catalog: DataCatalog) -> None:
        self._catalog = catalog

    def approve(self, sql: str, scope: UserScope) -> ApprovedQuery:
        query = parse_single_read_query(sql)
        self._ensure_no_cte_shadows_a_table(query)
        tables = catalog_table_references(query)
        self._ensure_tables_are_in_catalog(tables)
        self._ensure_no_pii_columns(query)
        ensure_no_star_over_users(query, tables)
        ensure_no_users_row_expansion(query, tables)
        self._apply_scope(tables, scope)
        return ApprovedQuery(sql=query.sql(dialect=DIALECT))

    def _ensure_tables_are_in_catalog(self, tables: list[exp.Table]) -> None:
        for table in tables:
            if not self._is_catalog_table(table):
                allowed = ", ".join(f"`{self._catalog.qualified_name(name)}`" for name in sorted(self._catalog.tables))
                raise QueryRejectedError(
                    RejectionReason.TABLE_NOT_ALLOWED,
                    f"Table `{table.sql(dialect=DIALECT)}` is not available. Use only: {allowed}.",
                )

    def _is_catalog_table(self, table: exp.Table) -> bool:
        project_matches = table.catalog.lower() in ("", self._catalog.project.lower())
        dataset_matches = table.db.lower() in ("", self._catalog.dataset.lower())
        return project_matches and dataset_matches and table.name.lower() in self._catalog.tables

    def _ensure_no_cte_shadows_a_table(self, query: exp.Query) -> None:
        """A CTE named like a table would make that table's references ambiguous and hide them from scoping."""
        for cte in query.find_all(exp.CTE):
            if cte.alias.lower() in self._catalog.tables:
                raise QueryRejectedError(
                    RejectionReason.TABLE_NOT_ALLOWED,
                    f"The CTE name `{cte.alias}` is a table name. Give the CTE a different name.",
                )

    def _ensure_no_pii_columns(self, query: exp.Query) -> None:
        """Fail closed: a personal-data name is refused wherever it appears (column, join key, alias), not only where
        the parser builds a column node, so constructs such as `JOIN ... USING (email)` cannot slip past."""
        for identifier in query.find_all(exp.Identifier):
            if self._catalog.is_pii_column(identifier.name):
                raise QueryRejectedError(
                    RejectionReason.PII_COLUMN,
                    f"`{identifier.name}` is personal data and cannot appear in a query, not even as a join key or "
                    "alias. Refer to customers by user_id and use aggregates for demographics.",
                )

    def _apply_scope(self, tables: list[exp.Table], scope: UserScope) -> None:
        for table in tables:
            table.replace(self._replacement_for(table, scope))

    def _replacement_for(self, table: exp.Table, scope: UserScope) -> exp.Expression:
        name = table.name.lower()
        alias = table.alias_or_name
        if scope.all_brands:
            return exp.table_(name, db=self._catalog.dataset, catalog=self._catalog.project, alias=alias)
        return self._scoped_view_select(name, scope.brands).subquery(alias=alias)

    def _scoped_view_select(self, table: str, brands: frozenset[str]) -> exp.Query:
        brand_literals = ", ".join(exp.Literal.string(brand).sql(dialect=DIALECT) for brand in sorted(brands))
        template = self._catalog.scoped_view_for(table).select_template
        view = sqlglot.parse_one(template.replace(BRANDS_PLACEHOLDER, brand_literals), read=DIALECT)
        if not isinstance(view, exp.Query):
            raise TypeError(f"scoped view for {table!r} is not a query")
        return view


def parse_single_read_query(sql: str) -> exp.Query:
    try:
        statements = [statement for statement in sqlglot.parse(sql, read=DIALECT) if statement is not None]
    except ParseError as error:
        message = f"The SQL could not be parsed: {describe(error)}"
        raise QueryRejectedError(RejectionReason.SYNTAX_ERROR, message) from error
    if len(statements) != 1:
        raise QueryRejectedError(RejectionReason.MULTIPLE_STATEMENTS, "Send exactly one SELECT statement.")
    statement = statements[0]
    if not isinstance(statement, exp.Query) or statement.find(*_WRITE_OR_SCRIPT_NODES) is not None:
        raise QueryRejectedError(RejectionReason.NOT_READ_ONLY, "Only read-only SELECT queries are allowed.")
    return statement


def describe(error: ParseError) -> str:
    """The parser's explanation and position, without the terminal colour codes of its default message."""
    details = [
        f"{detail['description']} (line {detail['line']}, column {detail['col']}, near {detail['highlight']!r})"
        for detail in error.errors
    ]
    return "; ".join(details) or str(error)


def catalog_table_references(query: exp.Query) -> list[exp.Table]:
    """Every table reference except references to the query's own CTEs."""
    cte_names = {cte.alias.lower() for cte in query.find_all(exp.CTE)}
    return [table for table in query.find_all(exp.Table) if table.db or table.name.lower() not in cte_names]


def ensure_no_star_over_users(query: exp.Query, tables: list[exp.Table]) -> None:
    if not any(table.name.lower() == USERS_TABLE for table in tables):
        return
    for star in query.find_all(exp.Star):
        if not isinstance(star.parent, exp.Count):
            raise QueryRejectedError(
                RejectionReason.PII_COLUMN,
                "`*` is not allowed in queries that read the users table, because it would expose personal data. "
                "List the columns you need.",
            )


def ensure_no_users_row_expansion(query: exp.Query, tables: list[exp.Table]) -> None:
    """Block `SELECT u` or `TO_JSON_STRING(u)`, which return a whole users row, personal data included."""
    users_aliases = {table.alias_or_name.lower() for table in tables if table.name.lower() == USERS_TABLE}
    for column in query.find_all(exp.Column):
        if not column.table and column.name.lower() in users_aliases:
            raise QueryRejectedError(
                RejectionReason.ROW_EXPANSION,
                f"`{column.name}` refers to whole users rows, which include personal data. Select specific columns.",
            )
