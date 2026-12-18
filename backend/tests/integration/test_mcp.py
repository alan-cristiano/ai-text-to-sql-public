import asyncio
import json
import os
from typing import Any

import pytest
from mcp import Client
from mcp_types import CallToolResult

from app.schema import SALES_TABLES
from app.sql_guard import MAX_ROWS
from mcp_server import create_server


def _call(tool: str, arguments: dict[str, Any] | None = None) -> CallToolResult:
    async def call() -> CallToolResult:
        server = create_server(os.environ["READONLY_DATABASE_URL"])
        async with Client(server) as client:
            return await client.call_tool(tool, arguments or {})

    return asyncio.run(call())


def _text(result: CallToolResult) -> str:
    return "\n".join(block.text for block in result.content if block.type == "text")


def test_lists_both_tools() -> None:
    async def list_names() -> set[str]:
        async with Client(create_server(os.environ["READONLY_DATABASE_URL"])) as client:
            return {tool.name for tool in (await client.list_tools()).tools}

    assert asyncio.run(list_names()) == {"get_schema", "run_query"}


def test_get_schema_returns_the_five_sales_tables() -> None:
    result = _call("get_schema")

    assert result.is_error is False
    text = _text(result)
    table_names = [block.split(":")[0] for block in text.split("\n\n")]
    assert table_names == list(SALES_TABLES)
    assert "usage_logs" not in text


def test_run_query_returns_columns_and_json_rows() -> None:
    result = _call("run_query", {"sql": "SELECT id, name FROM categories ORDER BY id LIMIT 2"})

    assert result.is_error is False
    payload = result.structured_content
    assert payload["columns"] == ["id", "name"]
    assert len(payload["rows"]) == 2
    assert payload["truncated"] is False


def test_run_query_converts_decimal_to_number() -> None:
    result = _call("run_query", {"sql": "SELECT sum(unit_price) AS total FROM order_items"})

    assert isinstance(result.structured_content["rows"][0][0], float)


def test_run_query_applies_the_row_limit() -> None:
    result = _call("run_query", {"sql": "SELECT id FROM order_items"})

    assert len(result.structured_content["rows"]) == MAX_ROWS
    assert result.structured_content["truncated"] is True


def test_run_query_runs_as_readonly_user() -> None:
    result = _call("run_query", {"sql": "SELECT current_user AS usuario"})

    assert json.loads(_text(result))["rows"] == [["readonly_user"]]


@pytest.mark.parametrize(
    ("sql", "reason"),
    [
        ("DELETE FROM orders", "apenas consultas SELECT"),
        ("UPDATE customers SET name = 'x'", "apenas consultas SELECT"),
        ("DROP TABLE orders", "apenas consultas SELECT"),
        ("SELECT 1; DELETE FROM orders", "exatamente um comando"),
        ("SELECT * FROM usage_logs", "usage_logs não é permitida"),
    ],
)
def test_run_query_refuses_what_the_guard_rejects(sql: str, reason: str) -> None:
    result = _call("run_query", {"sql": sql})

    assert result.is_error is True
    assert reason in _text(result)


def test_run_query_reports_database_errors() -> None:
    result = _call("run_query", {"sql": "SELECT nao_existe FROM orders"})

    assert result.is_error is True
    assert "erro do banco" in _text(result)
