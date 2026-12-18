
from decimal import Decimal
from uuid import uuid4

import psycopg

from app.costs import record_usage, session_total
from app.llm import LLMResponse

MODEL = "gemini-3.5-flash-lite"  


def _response(input_tokens: int, output_tokens: int) -> LLMResponse:
    return LLMResponse(
        text="ok", input_tokens=input_tokens, output_tokens=output_tokens, model=MODEL
    )


def test_records_one_row_with_tokens_and_cost(owner_conn: psycopg.Connection) -> None:
    session_id = uuid4()

    cost = record_usage(owner_conn, session_id, _response(1_200, 350))

    row = owner_conn.execute(
        "SELECT model, input_tokens, output_tokens, cost, created_at"
        " FROM usage_logs WHERE session_id = %s",
        (session_id,),
    ).fetchall()
    assert cost == Decimal("0.001235")
    assert len(row) == 1
    assert row[0][:4] == (MODEL, 1_200, 350, Decimal("0.001235"))
    assert row[0][4] is not None


def test_session_total_sums_only_that_session(owner_conn: psycopg.Connection) -> None:
    session_id, other_session = uuid4(), uuid4()
    record_usage(owner_conn, session_id, _response(1_000_000, 0))  # 0,30
    record_usage(owner_conn, session_id, _response(0, 100_000))  # 0,25
    record_usage(owner_conn, other_session, _response(0, 1_000_000))  # 2,50

    assert session_total(owner_conn, session_id) == Decimal("0.55")


def test_session_without_usage_totals_zero(owner_conn: psycopg.Connection) -> None:
    assert session_total(owner_conn, uuid4()) == Decimal("0")
