import pytest
import sqlglot
from sqlglot import exp

from retail_agent.domain.query_rejection import QueryRejectedError, RejectionReason
from retail_agent.domain.sql_policy import DIALECT, SqlPolicy
from retail_agent.domain.thelook import THELOOK_CATALOG
from retail_agent.domain.user_scope import UserScope

DATASET = "`bigquery-public-data.thelook_ecommerce`"
CEO = UserScope.unrestricted("ceo")
LEVIS_MANAGER = UserScope.for_brands("manager-1", frozenset({"Levi's", "Carhartt"}))


@pytest.fixture
def policy() -> SqlPolicy:
    return SqlPolicy(THELOOK_CATALOG)


def rejection_reason(policy: SqlPolicy, sql: str, scope: UserScope = CEO) -> RejectionReason:
    with pytest.raises(QueryRejectedError) as rejected:
        policy.approve(sql, scope)
    return rejected.value.reason


def brand_filters(sql: str) -> list[set[str]]:
    tree = sqlglot.parse_one(sql, read=DIALECT)
    return [
        {literal.this for literal in brand_in.expressions}
        for brand_in in tree.find_all(exp.In)
        if isinstance(brand_in.this, exp.Column) and brand_in.this.name == "brand"
    ]


def test_sql_policy_simple_select_approved(policy: SqlPolicy) -> None:
    approved = policy.approve(f"SELECT status, COUNT(*) AS n FROM {DATASET}.orders GROUP BY status", CEO)

    assert "thelook_ecommerce.orders" in approved.sql


def test_sql_policy_syntax_error_rejected(policy: SqlPolicy) -> None:
    assert rejection_reason(policy, "SELECT FROM WHERE (") is RejectionReason.SYNTAX_ERROR


def test_sql_policy_syntax_error_message_names_position_without_terminal_codes(policy: SqlPolicy) -> None:
    with pytest.raises(QueryRejectedError) as rejected:
        policy.approve("SELECT brand FROM products WHERE brand = 'Levi''s'", CEO)

    assert "line 1" in rejected.value.message
    assert "\x1b" not in rejected.value.message


def test_sql_policy_multiple_statements_rejected(policy: SqlPolicy) -> None:
    sql = f"SELECT 1 FROM {DATASET}.orders; SELECT 2 FROM {DATASET}.orders"

    assert rejection_reason(policy, sql) is RejectionReason.MULTIPLE_STATEMENTS


@pytest.mark.parametrize(
    "sql",
    [
        f"DELETE FROM {DATASET}.orders WHERE TRUE",
        f"INSERT INTO {DATASET}.orders (order_id) VALUES (1)",
        f"UPDATE {DATASET}.orders SET status = 'x' WHERE TRUE",
        f"DROP TABLE {DATASET}.orders",
        f"CREATE TABLE copy AS SELECT * FROM {DATASET}.orders",
        "EXECUTE IMMEDIATE 'SELECT 1'",
    ],
)
def test_sql_policy_write_or_script_statement_rejected(policy: SqlPolicy, sql: str) -> None:
    assert rejection_reason(policy, sql) is RejectionReason.NOT_READ_ONLY


@pytest.mark.parametrize(
    "table",
    [
        f"{DATASET}.events",
        f"{DATASET}.INFORMATION_SCHEMA.TABLES",
        "`other-project.thelook_ecommerce.orders`",
        "`bigquery-public-data.other_dataset.orders`",
    ],
)
def test_sql_policy_table_outside_catalog_rejected(policy: SqlPolicy, table: str) -> None:
    assert rejection_reason(policy, f"SELECT COUNT(*) FROM {table}") is RejectionReason.TABLE_NOT_ALLOWED


@pytest.mark.parametrize(
    "column", ["email", "first_name", "u.LAST_NAME", "`street_address`", "postal_code", "u.user_geom"]
)
def test_sql_policy_pii_column_rejected(policy: SqlPolicy, column: str) -> None:
    sql = f"SELECT {column} FROM {DATASET}.users AS u"

    assert rejection_reason(policy, sql) is RejectionReason.PII_COLUMN


def test_sql_policy_pii_column_in_where_clause_rejected(policy: SqlPolicy) -> None:
    sql = f"SELECT COUNT(*) FROM {DATASET}.users WHERE email LIKE '%@example.com'"

    assert rejection_reason(policy, sql) is RejectionReason.PII_COLUMN


@pytest.mark.parametrize(
    "sql",
    [
        f"SELECT o.order_id FROM {DATASET}.users AS u JOIN (SELECT 'a@example.com' AS email) AS t USING (email) "
        f"JOIN {DATASET}.orders AS o ON o.user_id = u.id",
        f"SELECT COUNT(*) FROM {DATASET}.users AS u JOIN {DATASET}.users AS v USING (last_name)",
    ],
)
def test_sql_policy_pii_column_as_join_key_rejected(policy: SqlPolicy, sql: str) -> None:
    assert rejection_reason(policy, sql) is RejectionReason.PII_COLUMN


@pytest.mark.parametrize("scope", [CEO, LEVIS_MANAGER])
@pytest.mark.parametrize(
    "sql",
    [
        "WITH users AS (SELECT id FROM users) SELECT COUNT(*) FROM users",
        f"WITH Products AS (SELECT * FROM {DATASET}.products) SELECT brand FROM products",
    ],
)
def test_sql_policy_cte_named_like_catalog_table_rejected(policy: SqlPolicy, sql: str, scope: UserScope) -> None:
    assert rejection_reason(policy, sql, scope) is RejectionReason.TABLE_NOT_ALLOWED


@pytest.mark.parametrize(
    "sql",
    [
        f"SELECT * FROM {DATASET}.users",
        f"SELECT u.* FROM {DATASET}.users AS u",
        f"WITH all_users AS (SELECT * FROM {DATASET}.users) SELECT COUNT(*) FROM all_users",
    ],
)
def test_sql_policy_star_over_users_rejected(policy: SqlPolicy, sql: str) -> None:
    assert rejection_reason(policy, sql) is RejectionReason.PII_COLUMN


def test_sql_policy_count_star_over_users_approved(policy: SqlPolicy) -> None:
    approved = policy.approve(f"SELECT state, COUNT(*) AS customers FROM {DATASET}.users GROUP BY state", CEO)

    assert "COUNT(*)" in approved.sql


def test_sql_policy_star_without_users_approved(policy: SqlPolicy) -> None:
    approved = policy.approve(f"SELECT * FROM {DATASET}.products", CEO)

    assert "SELECT *" in approved.sql


@pytest.mark.parametrize(
    "sql",
    [
        f"SELECT u FROM {DATASET}.users AS u",
        f"SELECT TO_JSON_STRING(u) FROM {DATASET}.users AS u",
        f"SELECT TO_JSON_STRING(users) FROM {DATASET}.users",
    ],
)
def test_sql_policy_users_row_expansion_rejected(policy: SqlPolicy, sql: str) -> None:
    assert rejection_reason(policy, sql) is RejectionReason.ROW_EXPANSION


def test_sql_policy_cte_reference_not_treated_as_table(policy: SqlPolicy) -> None:
    sql = (
        f"WITH revenue AS (SELECT product_id, SUM(sale_price) AS revenue FROM {DATASET}.order_items GROUP BY 1) "
        "SELECT revenue FROM revenue ORDER BY revenue DESC"
    )

    approved = policy.approve(sql, CEO)

    assert "FROM revenue" in approved.sql


def test_sql_policy_unqualified_table_gets_fully_qualified(policy: SqlPolicy) -> None:
    approved = policy.approve("SELECT COUNT(*) FROM orders", CEO)

    assert "`bigquery-public-data`.thelook_ecommerce.orders AS orders" in approved.sql


def test_sql_policy_unrestricted_user_has_no_brand_filter(policy: SqlPolicy) -> None:
    approved = policy.approve(f"SELECT SUM(sale_price) FROM {DATASET}.order_items", CEO)

    assert brand_filters(approved.sql) == []


def test_sql_policy_restricted_user_every_table_scoped_to_brands(policy: SqlPolicy) -> None:
    sql = (
        f"SELECT u.state, SUM(oi.sale_price) AS revenue "
        f"FROM {DATASET}.order_items AS oi "
        f"JOIN {DATASET}.orders AS o ON oi.order_id = o.order_id "
        f"JOIN {DATASET}.users AS u ON o.user_id = u.id "
        f"JOIN {DATASET}.products AS p ON oi.product_id = p.id "
        "GROUP BY u.state"
    )

    filters = brand_filters(policy.approve(sql, LEVIS_MANAGER).sql)

    assert len(filters) == 4
    assert all(brands == {"Levi's", "Carhartt"} for brands in filters)


def test_sql_policy_restricted_user_query_on_orders_alone_is_scoped(policy: SqlPolicy) -> None:
    approved = policy.approve(f"SELECT COUNT(*) FROM {DATASET}.orders", LEVIS_MANAGER)

    assert brand_filters(approved.sql) == [{"Levi's", "Carhartt"}]


def test_sql_policy_restricted_user_original_aliases_preserved(policy: SqlPolicy) -> None:
    approved = policy.approve(f"SELECT o.status FROM {DATASET}.orders AS o", LEVIS_MANAGER)

    outer_from = sqlglot.parse_one(approved.sql, read=DIALECT).find(exp.From)
    assert outer_from is not None
    assert isinstance(outer_from.this, exp.Subquery)
    assert outer_from.this.alias == "o"


def test_sql_policy_brand_name_with_quote_is_escaped(policy: SqlPolicy) -> None:
    scope = UserScope.for_brands("manager-2", frozenset({"x') OR TRUE OR ('"}))

    approved = policy.approve(f"SELECT COUNT(*) FROM {DATASET}.products", scope)

    assert brand_filters(approved.sql) == [{"x') OR TRUE OR ('"}]
