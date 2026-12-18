from datetime import date, datetime
from decimal import Decimal

import pytest
import sqlglot
from sqlglot import exp

from app.sql_guard import MAX_ROWS, QueryResult, SqlRejected, json_rows, validate_select


def _limit_of(sql: str) -> int | None:
    tree = sqlglot.parse_one(sql, dialect="postgres")
    limit = tree.args.get("limit")
    if limit is None:
        return None
    return int(limit.expression.name)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT name FROM customers",
        "SELECT o.id, c.name FROM orders o JOIN customers c ON c.id = o.customer_id",
        "SELECT state, count(*) FROM customers GROUP BY state HAVING count(*) > 1",
        "WITH totals AS (SELECT order_id, sum(quantity) AS q FROM order_items GROUP BY order_id)"
        " SELECT * FROM totals",
        "SELECT name FROM customers UNION SELECT name FROM products",
        "SELECT id FROM public.orders",
        "SELECT id FROM orders WHERE customer_id IN (SELECT id FROM customers)",
        "SELECT date_trunc('month', order_date), count(*) FROM orders GROUP BY 1",
    ],
    ids=["select", "join", "aggregate", "cte", "union", "schema_public", "subquery", "function"],
)
def test_accepts_read_only_queries(sql: str) -> None:
    validated = validate_select(sql)

    assert validated.upper().startswith(("SELECT", "WITH"))


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO categories (name) VALUES ('x')",
        "UPDATE products SET price = 0",
        "DELETE FROM order_items",
        "DROP TABLE customers",
        "CREATE TABLE evil (id int)",
        "COPY customers TO '/tmp/out.csv'",
        "SELECT * INTO copy_of_customers FROM customers",
        "SELECT 1; DROP TABLE customers",
        "SELECT pg_sleep(10)",
        "SELECT pg_terminate_backend(1)",
        "SELECT lo_import('/etc/passwd')",
        "SELECT dblink_exec('host=x', 'DROP TABLE customers')",
        "SELECT pg_read_file('/etc/passwd')",
        "SELECT * FROM usage_logs",
        "SELECT * FROM pg_catalog.pg_authid",
        "SELECT * FROM information_schema.tables",
        "SELECT * FROM customers FOR UPDATE",
        "WITH x AS (DELETE FROM orders RETURNING *) SELECT * FROM x",
        "",
        "SELECT FROM WHERE (",
    ],
    ids=[
        "insert",
        "update",
        "delete",
        "drop",
        "create",
        "copy",
        "select_into",
        "multiple_statements",
        "pg_sleep",
        "pg_terminate_backend",
        "lo_import",
        "dblink",
        "pg_read_file",
        "table_outside_list",
        "pg_catalog",
        "information_schema",
        "for_update",
        "cte_with_delete",
        "empty",
        "unparseable",
    ],
)
def test_rejects_unsafe_or_invalid_sql(sql: str) -> None:
    with pytest.raises(SqlRejected):
        validate_select(sql)


def test_rejection_message_explains_the_reason() -> None:
    with pytest.raises(SqlRejected, match="usage_logs"):
        validate_select("SELECT * FROM usage_logs")


def test_adds_limit_when_missing() -> None:
    assert _limit_of(validate_select("SELECT name FROM customers")) == MAX_ROWS


def test_caps_limit_above_max() -> None:
    assert _limit_of(validate_select("SELECT name FROM customers LIMIT 5000")) == MAX_ROWS


def test_keeps_smaller_limit() -> None:
    assert _limit_of(validate_select("SELECT name FROM customers LIMIT 5")) == 5


def test_limit_applies_to_whole_union() -> None:
    validated = validate_select("SELECT name FROM customers UNION SELECT name FROM products")

    assert isinstance(sqlglot.parse_one(validated, dialect="postgres"), exp.Union)
    assert _limit_of(validated) == MAX_ROWS


def test_max_rows_is_configurable() -> None:
    assert _limit_of(validate_select("SELECT name FROM customers", max_rows=10)) == 10


def test_json_rows_converts_decimal_and_dates() -> None:
    result = QueryResult(
        columns=["total", "dia", "momento", "nome"],
        rows=[(Decimal("12.50"), date(2026, 1, 2), datetime(2026, 1, 2, 3, 4), "Ana")],
        truncated=False,
    )

    assert json_rows(result) == [[12.5, "2026-01-02", "2026-01-02T03:04:00", "Ana"]]
