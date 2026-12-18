
import os
from collections.abc import Iterator
from datetime import datetime
from uuid import UUID, uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.costs import record_usage
from app.llm import LLMResponse
from app.main import app

MODEL = "gemini-3.5-flash-lite"  


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def committed_conn() -> Iterator[psycopg.Connection]:
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        yield conn


@pytest.fixture
def session_id(committed_conn: psycopg.Connection) -> Iterator[UUID]:
    session = uuid4()
    yield session
    committed_conn.execute("DELETE FROM usage_logs WHERE session_id = %s", (session,))


def _response(input_tokens: int, output_tokens: int) -> LLMResponse:
    return LLMResponse("ok", input_tokens, output_tokens, MODEL)


def test_returns_total_limit_and_calls_in_order(
    client: TestClient, committed_conn: psycopg.Connection, session_id: UUID
) -> None:
    record_usage(committed_conn, session_id, _response(1_200, 350))  # 0,001235
    record_usage(committed_conn, session_id, _response(1_000_000, 0))  # 0,30

    response = client.get(f"/api/sessions/{session_id}/costs")

    assert response.status_code == 200
    body = response.json()
    assert body["session_id"] == str(session_id)
    assert body["total_cost"] == pytest.approx(0.301235)
    assert body["limit"] == 0.50
    calls = body["calls"]
    assert [
        (call["model"], call["input_tokens"], call["output_tokens"], call["cost"]) for call in calls
    ] == [(MODEL, 1_200, 350, 0.001235), (MODEL, 1_000_000, 0, 0.3)]
    created = [datetime.fromisoformat(call["created_at"]) for call in calls]
    assert created == sorted(created)


def test_ignores_other_sessions(
    client: TestClient, committed_conn: psycopg.Connection, session_id: UUID
) -> None:
    other_session = uuid4()
    record_usage(committed_conn, other_session, _response(0, 1_000_000))
    try:
        body = client.get(f"/api/sessions/{session_id}/costs").json()
    finally:
        committed_conn.execute("DELETE FROM usage_logs WHERE session_id = %s", (other_session,))

    assert body["total_cost"] == 0
    assert body["calls"] == []


def test_session_without_usage_returns_zero_and_no_calls(
    client: TestClient, session_id: UUID
) -> None:
    response = client.get(f"/api/sessions/{session_id}/costs")

    assert response.status_code == 200
    assert response.json() == {
        "session_id": str(session_id),
        "total_cost": 0,
        "limit": 0.50,
        "calls": [],
    }


def test_invalid_session_id_returns_422(client: TestClient) -> None:
    assert client.get("/api/sessions/nao-e-uuid/costs").status_code == 422
