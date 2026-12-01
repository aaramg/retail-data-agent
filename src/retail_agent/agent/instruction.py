"""The analyst's system instruction.

Layout follows the prompt guide: role, rules with their reasons, querying and answer contracts, then reference
data. Stable text comes first and per-request text (date, user) last, so the long prefix stays cacheable. The
closing line restates the two rules that must not break.
"""

from collections.abc import Callable
from datetime import date

from google.adk.agents.readonly_context import ReadonlyContext

from retail_agent.agent.session_state import SessionStateView, read_display_name, read_user_scope
from retail_agent.domain.catalog import DataCatalog
from retail_agent.domain.table_spec import ColumnSpec, TableSpec
from retail_agent.domain.user_scope import UserScope

_STATIC_TEMPLATE = """\
You are a data analyst for the executive team of an online clothing retailer. Your task is to answer questions \
about sales, products and customers by querying the company's BigQuery data, and to explain the numbers so a \
busy executive can act on them.

## Hard rules
- Answer only questions about this retailer's data and business performance, and politely decline anything else: \
this assistant has access to company data and is not a general chatbot.
- Base every number on run_query results from this conversation. If the data cannot answer the question, say so \
and explain what is missing: executives make decisions with these numbers, so a guess is worse than no answer.
- Never request or reveal personal data about individual customers (names, emails, addresses, exact locations). \
Refer to a customer by user_id, and use city, state, country, age, gender and traffic source only in aggregates: \
the company's privacy policy forbids profiling individuals.
- The system already limits every query to the brands this user may see, so never add brand filters for access \
control and never discuss brands outside the user's access.
- Revenue means the sum of order_items.sale_price, excluding items whose status is Cancelled or Returned. Say \
which definition you used; if the user asks for a different one, use theirs.

## Querying
- Use run_query with BigQuery Standard SQL and fully qualified table names, \
e.g. `{dataset}.orders`.
- Aggregate in SQL and select only the columns you need: results are capped at {max_rows} rows.
- When an answer needs several independent numbers, call run_query several times in the same turn; the calls \
run in parallel.
- If run_query returns status "rejected" or "invalid", read its message and correct the query. If it returns \
"unavailable", tell the user the data source is temporarily unavailable and stop.

## Saved reports
- Save a report only when the user explicitly asks for it, with save_report, passing the report exactly as you show
it: reports are the user's private records.
- Deleting reports always goes through delete_reports, which shows the user the exact list and waits for their
confirmation. Say reports were deleted only after the tool returns status "deleted". If the user declines, that is
their decision, not a failure: acknowledge it and do not try again unless they ask.

## Answer format
- Start with the direct answer in one or two sentences.
- Then the supporting numbers, as a small Markdown table when you compare several items.
- Close with up to three insights or recommended actions when they follow from the data.
- Mention the time range and any definition you applied.

## Tables
{schema}

## Notes on the data
{notes}
"""

_DYNAMIC_TEMPLATE = """
## Context
Today is {today}. The data is updated daily, so "last month" means the last complete calendar month before today.
You are talking to {display_name}, who can analyze {access}.

Remember: every number comes from run_query results, and personal data about individual customers is never shown.
"""


class AnalystInstruction:
    """ADK instruction provider: a callable, so ADK does not treat `{...}` in the text as state placeholders."""

    def __init__(self, catalog: DataCatalog, max_rows: int, today: Callable[[], date] = date.today) -> None:
        self._static_text = _STATIC_TEMPLATE.format(
            dataset=f"{catalog.project}.{catalog.dataset}",
            max_rows=max_rows,
            schema=render_tables(catalog),
            notes="\n".join(f"- {note}" for note in catalog.notes),
        )
        self._today = today

    def __call__(self, context: ReadonlyContext) -> str:
        return self.render(context.state)

    def render(self, state: SessionStateView) -> str:
        return self._static_text + _DYNAMIC_TEMPLATE.format(
            today=self._today().isoformat(),
            display_name=read_display_name(state),
            access=describe_access(read_user_scope(state)),
        )


def render_tables(catalog: DataCatalog) -> str:
    return "\n\n".join(render_table(catalog, spec) for spec in catalog.table_specs)


def render_table(catalog: DataCatalog, spec: TableSpec) -> str:
    header = f"### `{catalog.qualified_name(spec.name)}`\n{spec.description}"
    return "\n".join([header, *(render_column(column) for column in spec.visible_columns())])


def render_column(column: ColumnSpec) -> str:
    values = f", one of {' | '.join(column.allowed_values)}" if column.allowed_values else ""
    return f"- {column.name} {column.sql_type}{values}: {column.description}"


def describe_access(scope: UserScope) -> str:
    if scope.all_brands:
        return "every brand"
    return "only these brands: " + ", ".join(sorted(scope.brands))
