from datetime import date

from retail_agent.agent.instruction import AnalystInstruction
from retail_agent.agent.session_state import initial_session_state
from retail_agent.domain.table_schema import ColumnSchema, TableSchema
from retail_agent.domain.thelook import THELOOK_CATALOG
from retail_agent.domain.user_directory import UserProfile
from retail_agent.domain.user_scope import UserScope

USERS_SCHEMA = TableSchema(
    name="users",
    columns=(
        ColumnSchema(name="id", data_type="INTEGER"),
        ColumnSchema(name="email", data_type="STRING"),
        ColumnSchema(name="state", data_type="STRING"),
    ),
)


def render_for(scope: UserScope, display_name: str = "Someone") -> str:
    instruction = AnalystInstruction(THELOOK_CATALOG, (USERS_SCHEMA,), max_rows=200, today=lambda: date(2026, 12, 1))
    return instruction.render(initial_session_state(UserProfile(display_name=display_name, scope=scope)))


def test_analyst_instruction_pii_columns_not_shown_to_model() -> None:
    text = render_for(UserScope.unrestricted("ceo"))

    assert "state STRING" in text
    assert "email" not in text.split("## Tables")[1]


def test_analyst_instruction_restricted_user_access_listed() -> None:
    text = render_for(UserScope.for_brands("m", frozenset({"Levi's", "Carhartt"})), display_name="Brand manager")

    assert "You are talking to Brand manager, who can analyze only these brands: Carhartt, Levi's." in text


def test_analyst_instruction_dynamic_context_comes_last() -> None:
    text = render_for(UserScope.unrestricted("ceo"))

    assert text.index("## Tables") < text.index("## Context")
    assert "Today is 2026-12-01." in text
