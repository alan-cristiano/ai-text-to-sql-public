
import os
from collections.abc import Iterator

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict

TEST_DATABASE = "text_to_sql_test"
GATED_VARIABLES = ("DATABASE_URL", "READONLY_DATABASE_URL")


def _gate_errors() -> list[str]:
    errors = []
    for name in GATED_VARIABLES:
        url = os.environ.get(name, "").strip()
        if not url:
            errors.append(f"{name} não definida")
            continue
        try:
            database = conninfo_to_dict(url).get("dbname")
        except psycopg.ProgrammingError:
            errors.append(f"{name} inválida")
            continue
        if database != TEST_DATABASE:
            errors.append(f"{name} aponta para '{database}', esperado '{TEST_DATABASE}'")
    return errors


def pytest_configure(config: pytest.Config) -> None:
    errors = _gate_errors()
    if errors:
        pytest.exit("gate do banco de teste: " + "; ".join(errors), returncode=1)


@pytest.fixture
def owner_conn() -> Iterator[psycopg.Connection]:
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
        yield conn
        conn.rollback()


@pytest.fixture
def readonly_conn() -> Iterator[psycopg.Connection]:
    with psycopg.connect(os.environ["READONLY_DATABASE_URL"], autocommit=True) as conn:
        yield conn
