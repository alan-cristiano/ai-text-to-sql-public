import os
import sys
from typing import Any

import psycopg
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from app.schema import get_schema_text
from app.sql_guard import (
    SqlExecutionError,
    SqlRejected,
    execute_readonly,
    json_rows,
    validate_select,
)


def create_server(readonly_database_url: str) -> MCPServer:
    server = MCPServer(
        "text-to-sql",
        instructions=(
            "Banco PostgreSQL fictício de vendas. Chame get_schema antes de escrever SQL; "
            "run_query aceita só um SELECT sobre as tabelas de vendas."
        ),
    )

    def connect() -> psycopg.Connection:
        return psycopg.connect(readonly_database_url, autocommit=True)

    @server.tool()
    def get_schema() -> str:
        with connect() as conn:
            return get_schema_text(conn)

    @server.tool()
    def run_query(sql: str) -> dict[str, Any]:
        try:
            validated = validate_select(sql)
            with connect() as conn:
                result = execute_readonly(conn, validated)
        except (SqlRejected, SqlExecutionError) as error:
            raise ToolError(str(error)) from error
        return {"columns": result.columns, "rows": json_rows(result), "truncated": result.truncated}

    return server


def main() -> None:
    url = os.environ.get("READONLY_DATABASE_URL", "").strip()
    if not url:
        sys.exit("READONLY_DATABASE_URL não definida (veja .env.example)")
    create_server(url).run("stdio")


if __name__ == "__main__":
    main()
