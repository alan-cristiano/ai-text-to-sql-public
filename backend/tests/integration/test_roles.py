import psycopg
import pytest
from psycopg import errors

EXPECTED_SEED_COUNTS = {
    "customers": 200,
    "categories": 10,
    "products": 60,
    "orders": 1500,
    "order_items": 3762,
}


@pytest.mark.parametrize(("table", "expected"), EXPECTED_SEED_COUNTS.items())
def test_readonly_user_selects_seed_rows(
    readonly_conn: psycopg.Connection, table: str, expected: int
) -> None:
    row = readonly_conn.execute(f"SELECT count(*) FROM {table}").fetchone()

    assert row is not None
    assert row[0] == expected


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO categories (name) VALUES ('Categoria invasora')",
        "UPDATE products SET price = 0",
        "DELETE FROM order_items",
        "DROP TABLE customers",
    ],
    ids=["insert", "update", "delete", "drop"],
)
def test_readonly_user_cannot_write(readonly_conn: psycopg.Connection, statement: str) -> None:
    with pytest.raises(errors.InsufficientPrivilege):
        readonly_conn.execute(statement)


def test_readonly_user_cannot_read_usage_logs(readonly_conn: psycopg.Connection) -> None:
    with pytest.raises(errors.InsufficientPrivilege):
        readonly_conn.execute("SELECT * FROM usage_logs")
