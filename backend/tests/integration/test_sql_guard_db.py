import psycopg
import pytest

from app.sql_guard import (
    MAX_ROWS,
    SqlExecutionError,
    SqlTimeout,
    execute_readonly,
    validate_select,
)


def test_valid_select_returns_columns_and_rows(readonly_conn: psycopg.Connection) -> None:
    sql = validate_select("SELECT id, name FROM categories ORDER BY id LIMIT 3")

    result = execute_readonly(readonly_conn, sql)

    assert result.columns == ["id", "name"]
    assert len(result.rows) == 3
    assert result.truncated is False


def test_aggregate_with_join_matches_seed(readonly_conn: psycopg.Connection) -> None:
    sql = validate_select("SELECT count(*) FROM order_items oi JOIN orders o ON o.id = oi.order_id")

    result = execute_readonly(readonly_conn, sql)

    assert result.rows == [(3762,)]


def test_percent_sign_in_sql_is_not_a_placeholder(readonly_conn: psycopg.Connection) -> None:
    sql = validate_select("SELECT count(*) FROM customers WHERE name LIKE '%a%'")

    result = execute_readonly(readonly_conn, sql)

    assert result.rows[0][0] > 0


def test_result_is_truncated_at_max_rows(readonly_conn: psycopg.Connection) -> None:
    sql = validate_select("SELECT id FROM orders")

    result = execute_readonly(readonly_conn, sql)

    assert len(result.rows) == MAX_ROWS
    assert result.truncated is True


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO categories (name) VALUES ('Categoria invasora')",
        "UPDATE products SET price = 0",
        "DELETE FROM order_items",
        "DROP TABLE customers",
        "CREATE TABLE evil (id int)",
        "SELECT * INTO copy_of_customers FROM customers",
        "SELECT * FROM usage_logs",
    ],
    ids=["insert", "update", "delete", "drop", "create", "select_into", "usage_logs"],
)
def test_database_rejects_write_and_ddl_without_guard(
    readonly_conn: psycopg.Connection, statement: str
) -> None:
    with pytest.raises(SqlExecutionError):
        execute_readonly(readonly_conn, statement)


def test_database_did_not_change_after_rejected_writes(
    readonly_conn: psycopg.Connection,
) -> None:
    with pytest.raises(SqlExecutionError):
        execute_readonly(readonly_conn, "DELETE FROM order_items")

    result = execute_readonly(readonly_conn, "SELECT count(*) FROM order_items")

    assert result.rows == [(3762,)]


def test_long_query_is_cancelled_by_timeout(readonly_conn: psycopg.Connection) -> None:
    with pytest.raises(SqlTimeout):
        execute_readonly(readonly_conn, "SELECT pg_sleep(10)")


def test_connection_is_usable_after_error(readonly_conn: psycopg.Connection) -> None:
    with pytest.raises(SqlExecutionError):
        execute_readonly(readonly_conn, "SELECT * FROM tabela_inexistente")

    result = execute_readonly(readonly_conn, "SELECT 1")

    assert result.rows == [(1,)]
