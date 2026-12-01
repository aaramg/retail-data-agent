from datetime import date

from retail_agent.agent.instruction import AnalystInstruction
from retail_agent.agent.session_state import initial_session_state
from retail_agent.domain.thelook import THELOOK_CATALOG
from retail_agent.domain.user_directory import UserProfile
from retail_agent.domain.user_scope import UserScope


def render_for(scope: UserScope, display_name: str = "Someone") -> str:
    instruction = AnalystInstruction(THELOOK_CATALOG, max_rows=200, today=lambda: date(2026, 12, 1))
    return instruction.render(initial_session_state(UserProfile(display_name=display_name, scope=scope)))


def test_analyst_instruction_pii_columns_not_shown_to_model() -> None:
    tables = render_for(UserScope.unrestricted("ceo")).split("## Tables")[1].split("## Notes")[0]

    assert "- state STRING" in tables
    assert all(f"- {column} " not in tables for column in THELOOK_CATALOG.pii_columns)


def test_analyst_instruction_one_line_per_column_with_allowed_values() -> None:
    text = render_for(UserScope.unrestricted("ceo"))

    assert "- department STRING, one of Men | Women: " in text
    assert "### `bigquery-public-data.thelook_ecommerce.order_items`" in text


def test_analyst_instruction_restricted_user_access_listed() -> None:
    text = render_for(UserScope.for_brands("m", frozenset({"Levi's", "Carhartt"})), display_name="Brand manager")

    assert "You are talking to Brand manager, who can analyze only these brands: Carhartt, Levi's." in text


def test_analyst_instruction_dynamic_context_comes_last() -> None:
    text = render_for(UserScope.unrestricted("ceo"))

    assert text.index("## Tables") < text.index("## Context")
    assert "Today is 2026-12-01." in text
