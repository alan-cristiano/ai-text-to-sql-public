
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any

import psycopg
import sqlglot
from psycopg import errors
from sqlglot import exp

from app.schema import SALES_TABLES

MAX_ROWS = 200
STATEMENT_TIMEOUT = "5s"

_ALLOWED_SCHEMAS = ("", "public")
_BLOCKED_FUNCTIONS = (
    "pg_sleep",
    "pg_terminate_backend",
    "pg_cancel_backend",
    "pg_read_file",
    "pg_read_binary_file",
    "pg_ls_dir",
)
_BLOCKED_FUNCTION_PREFIXES = ("lo_", "dblink")
_WRITE_NODES = (exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Create, exp.Drop, exp.Copy)


class SqlRejected(Exception):
    """SQL recusado antes de chegar ao banco."""


class SqlExecutionError(Exception):
    """O banco recusou ou falhou ao executar o SQL."""


class SqlTimeout(SqlExecutionError):
    """A query passou do statement_timeout e foi cancelada."""


@dataclass(frozen=True)
class QueryResult:
    columns: list[str]
    rows: list[tuple[Any, ...]]
    truncated: bool


def json_rows(result: QueryResult) -> list[list[Any]]:
    return [[_json_value(value) for value in row] for row in result.rows]


def _json_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, date | datetime):
        return value.isoformat()
    return value


def validate_select(sql: str, *, max_rows: int = MAX_ROWS) -> str:
    try:
        statements = [s for s in sqlglot.parse(sql, dialect="postgres") if s is not None]
    except sqlglot.errors.ParseError as error:
        raise SqlRejected(f"SQL inválido: {error}") from error
    if len(statements) != 1:
        raise SqlRejected("envie exatamente um comando SQL")
    tree = statements[0]
    if not isinstance(tree, exp.Select | exp.SetOperation):
        raise SqlRejected("apenas consultas SELECT são permitidas")
    _check_read_only(tree)
    _check_functions(tree)
    _check_tables(tree)
    return _enforce_limit(tree, max_rows).sql(dialect="postgres")


def _check_read_only(tree: exp.Expression) -> None:
    if tree.find(*_WRITE_NODES):
        raise SqlRejected("comandos de escrita ou DDL não são permitidos")
    for select in tree.find_all(exp.Select):
        if select.args.get("into"):
            raise SqlRejected("SELECT ... INTO não é permitido")
        if select.args.get("locks"):
            raise SqlRejected("SELECT ... FOR UPDATE/SHARE não é permitido")


def _function_name(func: exp.Func) -> str:
    return (func.name if isinstance(func, exp.Anonymous) else func.sql_name()).lower()


def _check_functions(tree: exp.Expression) -> None:
    for func in tree.find_all(exp.Func):
        name = _function_name(func)
        if name in _BLOCKED_FUNCTIONS or name.startswith(_BLOCKED_FUNCTION_PREFIXES):
            raise SqlRejected(f"a função {name} não é permitida")


def _check_tables(tree: exp.Expression) -> None:
    cte_names = {cte.alias_or_name for cte in tree.find_all(exp.CTE)}
    for table in tree.find_all(exp.Table):
        if isinstance(table.this, exp.Func):  # ex.: FROM generate_series(...)
            continue
        if table.db not in _ALLOWED_SCHEMAS or table.catalog:
            raise SqlRejected(f"o schema {table.db} não é permitido; use só as tabelas de vendas")
        if table.name not in SALES_TABLES and table.name not in cte_names:
            raise SqlRejected(
                f"a tabela {table.name} não é permitida; tabelas disponíveis: "
                + ", ".join(SALES_TABLES)
            )


def _current_limit(tree: exp.Expression) -> int | None:
    limit = tree.args.get("limit")
    if limit is None:
        return None
    value = limit.expression
    if isinstance(value, exp.Literal) and value.is_int:
        return int(value.name)
    return None  


def _enforce_limit(tree: exp.Expression, max_rows: int) -> exp.Expression:
    current = _current_limit(tree)
    if current is None or current > max_rows:
        tree.set("limit", exp.Limit(expression=exp.Literal.number(max_rows)))
    return tree


def execute_readonly(
    conn: psycopg.Connection, sql: str, *, max_rows: int = MAX_ROWS
) -> QueryResult:
    try:
        with conn.transaction():
            conn.execute("SET TRANSACTION READ ONLY")
            conn.execute(f"SET LOCAL statement_timeout = '{STATEMENT_TIMEOUT}'")
            cursor = conn.execute(sql)
            if cursor.description is None:
                return QueryResult(columns=[], rows=[], truncated=False)
            columns = [column.name for column in cursor.description]
            rows = cursor.fetchall()
    except errors.QueryCanceled as error:
        raise SqlTimeout(
            f"a query passou do limite de {STATEMENT_TIMEOUT} e foi cancelada; simplifique-a"
        ) from error
    except psycopg.Error as error:
        message = error.diag.message_primary or str(error)
        raise SqlExecutionError(f"erro do banco: {message}") from error
    return QueryResult(columns=columns, rows=rows, truncated=len(rows) >= max_rows)
