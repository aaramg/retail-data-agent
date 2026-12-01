import pytest
from pydantic import ValidationError

from retail_agent.domain.catalog import DataCatalog, ScopedView
from retail_agent.domain.user_scope import UserScope


def test_data_catalog_table_without_scoped_view_rejected() -> None:
    with pytest.raises(ValidationError, match="scoped view"):
        DataCatalog(
            project="p",
            dataset="d",
            tables=frozenset({"orders", "users"}),
            pii_columns=frozenset({"email"}),
            scoped_views=(ScopedView(table="orders", select_template="SELECT * FROM o WHERE b IN ({brands})"),),
        )


def test_scoped_view_without_brands_placeholder_rejected() -> None:
    with pytest.raises(ValidationError, match="brands"):
        ScopedView(table="orders", select_template="SELECT * FROM orders")


def test_data_catalog_pii_column_check_is_case_insensitive() -> None:
    catalog = DataCatalog(
        project="p",
        dataset="d",
        tables=frozenset({"users"}),
        pii_columns=frozenset({"email"}),
        scoped_views=(ScopedView(table="users", select_template="SELECT * FROM u WHERE b IN ({brands})"),),
    )

    assert catalog.is_pii_column("EMAIL")


def test_user_scope_restricted_without_brands_rejected() -> None:
    with pytest.raises(ValidationError):
        UserScope.for_brands("manager", frozenset())


def test_user_scope_all_brands_with_brand_list_rejected() -> None:
    with pytest.raises(ValidationError):
        UserScope(user_id="ceo", all_brands=True, brands=frozenset({"Levi's"}))
