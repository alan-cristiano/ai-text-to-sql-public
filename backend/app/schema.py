from collections.abc import Iterable
from dataclasses import dataclass

import psycopg

SALES_TABLES = ("customers", "categories", "products", "orders", "order_items")

_COLUMNS_QUERY = """
SELECT
    t.relname,
    obj_description(t.oid, 'pg_class'),
    a.attname,
    format_type(a.atttypid, a.atttypmod),
    col_description(t.oid, a.attnum),
    EXISTS (
        SELECT FROM pg_constraint pk
        WHERE pk.conrelid = t.oid AND pk.contype = 'p' AND pk.conkey = ARRAY[a.attnum]
    ),
    (
        SELECT ref.relname || '.' || ref_col.attname
        FROM pg_constraint fk
        JOIN pg_class ref ON ref.oid = fk.confrelid
        JOIN pg_attribute ref_col
            ON ref_col.attrelid = fk.confrelid AND ref_col.attnum = fk.confkey[1]
        WHERE fk.conrelid = t.oid AND fk.contype = 'f' AND fk.conkey = ARRAY[a.attnum]
        LIMIT 1
    )
FROM pg_class t
JOIN pg_namespace n ON n.oid = t.relnamespace
JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum > 0 AND NOT a.attisdropped
WHERE n.nspname = 'public' AND t.relkind = 'r' AND t.relname = ANY(%(tables)s)
ORDER BY array_position(%(tables)s, t.relname::text), a.attnum
"""


@dataclass(frozen=True)
class Column:
    name: str
    type: str
    description: str | None
    primary_key: bool = False
    references: str | None = None  


@dataclass(frozen=True)
class Table:
    name: str
    description: str | None
    columns: tuple[Column, ...]


def load_schema(conn: psycopg.Connection) -> list[Table]:
    rows = conn.execute(_COLUMNS_QUERY, {"tables": list(SALES_TABLES)}).fetchall()
    descriptions: dict[str, str | None] = {}
    columns: dict[str, list[Column]] = {}
    for table, table_desc, name, type_, desc, primary_key, references in rows:
        descriptions[table] = table_desc
        columns.setdefault(table, []).append(Column(name, type_, desc, primary_key, references))
    return [Table(name, descriptions[name], tuple(cols)) for name, cols in columns.items()]


def get_schema_text(conn: psycopg.Connection) -> str:
    return format_schema(load_schema(conn))


def _with_description(text: str, description: str | None) -> str:
    return f"{text}: {description}" if description else text


def _format_column(column: Column) -> str:
    text = f"  {column.name} {column.type}"
    if column.primary_key:
        text += " PK"
    if column.references:
        text += f" FK -> {column.references}"
    return _with_description(text, column.description)


def format_schema(tables: Iterable[Table]) -> str:
    blocks = [
        "\n".join(
            [_with_description(table.name, table.description)]
            + [_format_column(column) for column in table.columns]
        )
        for table in tables
    ]
    return "\n\n".join(blocks)
