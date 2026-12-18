
import psycopg
import pytest

from app.sql_guard import execute_readonly, validate_select
from evals.dataset import EvalCase, load_dataset

CASES = load_dataset()


@pytest.mark.parametrize("case", CASES, ids=[case.id for case in CASES])
def test_reference_sql_runs_and_returns_rows(
    readonly_conn: psycopg.Connection, case: EvalCase
) -> None:
    result = execute_readonly(readonly_conn, validate_select(case.sql))

    assert result.rows
    assert result.truncated is False
