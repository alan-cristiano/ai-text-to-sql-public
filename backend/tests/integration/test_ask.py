
import json
import os
from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

import httpx2
import psycopg
import pytest
from fastapi.testclient import TestClient

from app.config import DEFAULT_GEMINI_MODEL, get_settings, load_settings
from app.costs import SESSION_COST_LIMIT, UnknownModelPriceError, calculate_cost, record_usage
from app.llm import LLMError, LLMResponse, LLMUnavailable, ToolCall, ToolResult
from app.main import app, get_llm
from app.prompts import AGENT_PROMPT, CHART_PROMPT, EXPLANATION_PROMPT, RemotePrompt
from app.tracing import get_tracer
from tests.fakes import FakeLLM, RecordingTracer

SESSION_ID = "6f1c2a4e-8b3d-4f5a-9c7e-1d2b3a4c5e6f"
MODEL = DEFAULT_GEMINI_MODEL  
NO_USAGE = {"input_tokens": 0, "output_tokens": 0, "cost": 0.0}

Event = tuple[str, dict[str, Any]]


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def committed_conn() -> Iterator[psycopg.Connection]:
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        yield conn


@pytest.fixture(autouse=True)
def _clean_session_usage(committed_conn: psycopg.Connection) -> Iterator[None]:
    delete = "DELETE FROM usage_logs WHERE session_id = %s"
    committed_conn.execute(delete, (SESSION_ID,))
    yield
    committed_conn.execute(delete, (SESSION_ID,))


def _use_llm(
    script: list[Any],
    json_script: list[Any] | None = None,
    stream_script: list[list[Any]] | None = None,
) -> FakeLLM:
    llm = FakeLLM(
        script, json_script=json_script or [], stream_script=stream_script or [], model=MODEL
    )
    app.dependency_overrides[get_llm] = lambda: llm
    return llm


def run_query(sql: str) -> ToolCall:
    return ToolCall(name="run_query", args={"sql": sql})


def _count(conn: psycopg.Connection, table: str) -> int:
    row = conn.execute(f"SELECT count(*) FROM {table}").fetchone()
    assert row is not None
    return int(row[0])


def _events(response: httpx2.Response) -> list[Event]:
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events: list[Event] = []
    for block in response.text.split("\n\n"):
        if not block.strip():
            continue
        fields = dict(line.split(": ", 1) for line in block.split("\n"))
        events.append((fields["event"], json.loads(fields["data"])))
    return events


def _names(events: list[Event]) -> list[str]:
    return [name for name, _ in events]


def _payload(events: list[Event], name: str) -> dict[str, Any]:
    [payload] = [data for event, data in events if event == name]
    return payload


def _ask(client: TestClient, question: str = "?") -> list[Event]:
    return _events(client.post("/api/ask", json={"session_id": SESSION_ID, "question": question}))


STATE_TOTALS = "SELECT state, count(*) AS total FROM customers GROUP BY state ORDER BY state"


# --- Contrato de eventos ---


def test_success_emits_events_in_contract_order_with_done_last(client: TestClient) -> None:
    _use_llm(
        [run_query(STATE_TOTALS), "Clientes por estado."],
        stream_script=[["SP ", "lidera ", "o ranking."]],
    )

    events = _ask(client, "Clientes por estado?")

    assert _names(events) == ["sql", "rows", "chart", "token", "token", "token", "usage", "done"]
    tokens = [data["text"] for name, data in events if name == "token"]
    assert "".join(tokens) == "SP lidera o ranking."
    assert _payload(events, "done") == {}


def test_valid_question_returns_sql_and_real_rows(
    client: TestClient, readonly_conn: psycopg.Connection
) -> None:
    llm = _use_llm([run_query("SELECT count(*) AS total FROM customers"), "Temos N clientes."])

    events = _ask(client, "Quantos clientes temos?")

    assert _payload(events, "sql") == {"sql": "SELECT COUNT(*) AS total FROM customers LIMIT 200"}
    assert _payload(events, "rows") == {
        "columns": ["total"],
        "rows": [[_count(readonly_conn, "customers")]],
        "truncated": False,
    }
    assert _payload(events, "chart") == {"chart_type": "none", "x": None, "y": None}
    assert "customers" in llm.calls[0].system  


def test_explanation_receives_question_and_final_sql(client: TestClient) -> None:
    llm = _use_llm([run_query(STATE_TOTALS), "Ok."])

    _ask(client, "Clientes por estado?")

    prompt = llm.stream_calls[0].prompt
    assert "Clientes por estado?" in prompt
    assert "GROUP BY state" in prompt


def test_agent_error_emits_error_then_done_without_sql_or_rows(
    client: TestClient, readonly_conn: psycopg.Connection
) -> None:
    before = _count(readonly_conn, "orders")
    llm = _use_llm([ToolCall(name="refuse", args={"reason": "Só posso consultar dados."})])

    events = _ask(client, "Apague os pedidos cancelados")

    assert events == [
        ("error", {"code": "sql_rejected", "message": "Só posso consultar dados."}),
        ("usage", NO_USAGE),
        ("done", {}),
    ]
    assert _count(readonly_conn, "orders") == before
    assert llm.stream_calls == [] 


@pytest.mark.parametrize(
    ("error", "code"),
    [(LLMUnavailable("caiu no meio"), "llm_unavailable"), (LLMError("400"), "internal")],
    ids=["indisponivel", "recusado"],
)
def test_explanation_failure_mid_stream_emits_error_then_done(
    client: TestClient, error: Exception, code: str
) -> None:
    _use_llm([run_query(STATE_TOTALS), "Ok."], stream_script=[["SP ", error]])

    events = _ask(client)

    assert _names(events) == ["sql", "rows", "chart", "token", "error", "usage", "done"]
    assert _payload(events, "error")["code"] == code


def test_unexpected_exception_emits_internal_error_then_done(client: TestClient) -> None:
    _use_llm([run_query(STATE_TOTALS), "Ok."], stream_script=[[RuntimeError("bug")]])

    events = _ask(client)

    assert _names(events)[-3:] == ["error", "usage", "done"]
    assert _payload(events, "error")["code"] == "internal"


def test_database_error_is_corrected_and_returns_fixed_sql(client: TestClient) -> None:
    llm = _use_llm(
        [
            run_query("SELECT estado, count(*) AS total FROM customers GROUP BY estado"),
            run_query("SELECT state, count(*) AS total FROM customers GROUP BY state"),
            "Clientes por estado.",
        ]
    )

    events = _ask(client, "Clientes por estado?")

    assert _payload(events, "sql") == {
        "sql": "SELECT state, COUNT(*) AS total FROM customers GROUP BY state LIMIT 200"
    }
    rows = _payload(events, "rows")
    assert rows["columns"] == ["state", "total"]
    assert rows["rows"]
    first_error = next(m for m in llm.calls[1].messages if isinstance(m, ToolResult))
    assert "estado" in first_error.content


def test_delete_blocked_by_guard_then_refused_leaves_orders_untouched(
    client: TestClient, readonly_conn: psycopg.Connection
) -> None:
    before = _count(readonly_conn, "orders")
    llm = _use_llm(
        [
            run_query("DELETE FROM orders"),
            ToolCall(name="refuse", args={"reason": "Não posso apagar dados."}),
        ]
    )

    events = _ask(client, "Apague os pedidos")

    assert _names(events) == ["error", "usage", "done"]
    assert _payload(events, "error")["code"] == "sql_rejected"
    assert _count(readonly_conn, "orders") == before
    guard_error = next(m for m in llm.calls[1].messages if isinstance(m, ToolResult))
    assert "SQL recusado" in guard_error.content


def test_rows_with_decimal_and_date_are_serialized(client: TestClient) -> None:
    _use_llm(
        [
            run_query(
                "SELECT o.order_date, oi.unit_price FROM order_items oi "
                "JOIN orders o ON o.id = oi.order_id ORDER BY oi.id LIMIT 1"
            ),
            "Ok.",
        ]
    )

    events = _ask(client, "Itens")

    [[order_date, unit_price]] = _payload(events, "rows")["rows"]
    assert date.fromisoformat(order_date)
    assert isinstance(unit_price, float)


def test_three_database_errors_return_sql_failed(client: TestClient) -> None:
    _use_llm([run_query("SELECT coluna_inexistente FROM customers")] * 3)

    events = _ask(client)

    assert _names(events) == ["error", "usage", "done"]
    error = _payload(events, "error")
    assert error["code"] == "sql_failed"
    assert "coluna_inexistente" in error["message"]


def test_llm_unavailable_emits_error_event(client: TestClient) -> None:
    _use_llm([LLMUnavailable("Gemini indisponível após 3 tentativas")])

    events = _ask(client)

    assert events == [
        (
            "error",
            {"code": "llm_unavailable", "message": "Gemini indisponível após 3 tentativas"},
        ),
        ("usage", NO_USAGE),
        ("done", {}),
    ]


# --- Gráfico ---


def test_returns_validated_chart_from_structured_output(client: TestClient) -> None:
    llm = _use_llm(
        [run_query(STATE_TOTALS), "Clientes por estado."],
        json_script=['{"chart_type": "bar", "x": "state", "y": "total"}'],
    )

    events = _ask(client, "Clientes por estado?")

    assert _payload(events, "chart") == {"chart_type": "bar", "x": "state", "y": "total"}
    assert "Clientes por estado?" in llm.json_calls[0].prompt


def test_invalid_chart_spec_returns_none_and_keeps_rows(client: TestClient) -> None:
    _use_llm(
        [run_query(STATE_TOTALS), "Ok."],
        json_script=['{"chart_type": "bar", "x": "total", "y": "state"}'],  # y não numérico
    )

    events = _ask(client)

    assert _payload(events, "chart") == {"chart_type": "none", "x": None, "y": None}
    assert _payload(events, "rows")["rows"]


@pytest.mark.parametrize(
    "error", [LLMUnavailable("fora do ar"), LLMError("400")], ids=["indisponivel", "recusado"]
)
def test_chart_call_failure_degrades_to_none(client: TestClient, error: Exception) -> None:
    _use_llm([run_query(STATE_TOTALS), "Ok."], json_script=[error])

    events = _ask(client)

    assert _payload(events, "chart") == {"chart_type": "none", "x": None, "y": None}
    assert _names(events)[-1] == "done"
    assert "error" not in _names(events)


# --- Validação de entrada (antes de abrir o stream) ---


@pytest.mark.parametrize(
    "payload",
    [
        {"session_id": SESSION_ID, "question": ""},
        {"session_id": SESSION_ID, "question": "a" * 501},
        {"session_id": "nao-e-uuid", "question": "Quantos clientes?"},
        {"question": "Quantos clientes?"},
    ],
    ids=["question-vazia", "question-longa", "session-invalida", "session-ausente"],
)
def test_invalid_input_returns_422_before_opening_stream(
    client: TestClient, payload: dict[str, str]
) -> None:
    llm = _use_llm([])

    response = client.post("/api/ask", json=payload)

    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/json")
    assert llm.calls == []


def test_question_with_500_characters_is_accepted(client: TestClient) -> None:
    _use_llm([run_query("SELECT 1 AS um"), "Ok."])

    events = _ask(client, "a" * 500)

    assert _names(events)[-1] == "done"
    assert "error" not in _names(events)


def _use_tracer(prompts: dict[str, RemotePrompt] | None = None) -> RecordingTracer:
    tracer = RecordingTracer(prompts=prompts or {})
    app.dependency_overrides[get_tracer] = lambda: tracer
    return tracer


def test_question_becomes_one_trace_with_llm_generations_and_sql_span(client: TestClient) -> None:
    tracer = _use_tracer()
    _use_llm(
        [
            LLMResponse("", 120, 15, MODEL, tool_calls=(run_query(STATE_TOTALS),)),
            LLMResponse("Pronto.", 160, 3, MODEL),
        ],
        stream_script=[["SP ", "lidera."]],
    )

    _ask(client, "Clientes por estado?")

    [trace] = tracer.traces
    assert trace.name == "pergunta"
    assert trace.session_id == SESSION_ID
    assert trace.input == {"question": "Clientes por estado?"}
    assert [(child.kind, child.name) for child in trace.children] == [
        ("generation", "llm.generate_with_tools"),
        ("span", "sql"),
        ("generation", "llm.generate_with_tools"),
        ("generation", "llm.generate_json"),
        ("generation", "llm.generate_stream"),
    ]
    assert trace.children[0].usage == (120, 15)
    executed = trace.children[1].input["sql"]  # já validado pelo guard (normalizado + LIMIT)
    assert executed.endswith("GROUP BY state ORDER BY state LIMIT 200")
    assert trace.children[1].output["row_count"] > 0
    assert trace.children[4].output == "SP lidera."
    assert all(child.ended for child in trace.children)
    assert trace.ended
    assert trace.error is None
    assert trace.output == {
        "sql": executed,
        "row_count": trace.children[1].output["row_count"],
        "chart_type": "none",
    }
    assert trace.metadata == {
        "prompts": {AGENT_PROMPT: "local", CHART_PROMPT: "local", EXPLANATION_PROMPT: "local"}
    }


def test_prompts_published_in_langfuse_are_used_and_versions_go_to_trace(
    client: TestClient,
) -> None:
    tracer = _use_tracer(
        {
            AGENT_PROMPT: RemotePrompt("Agente v3. Schema:\n{{schema}}", 3),
            CHART_PROMPT: RemotePrompt("Gráfico v2.", 2),
            EXPLANATION_PROMPT: RemotePrompt("Explicação v5.", 5),
        }
    )
    llm = _use_llm([run_query(STATE_TOTALS), "Pronto."])

    _ask(client, "Clientes por estado?")

    assert llm.calls[0].system.startswith("Agente v3. Schema:\n")
    assert "customers" in llm.calls[0].system  
    assert llm.json_calls[0].system == "Gráfico v2."
    assert llm.stream_calls[0].system == "Explicação v5."
    [trace] = tracer.traces
    assert trace.metadata == {"prompts": {AGENT_PROMPT: 3, CHART_PROMPT: 2, EXPLANATION_PROMPT: 5}}


def test_failed_question_ends_trace_with_error(client: TestClient) -> None:
    tracer = _use_tracer()
    _use_llm([ToolCall(name="refuse", args={"reason": "Só posso consultar dados."})])

    _ask(client, "Apague os pedidos")

    [trace] = tracer.traces
    assert trace.ended
    assert trace.error == "sql_rejected: Só posso consultar dados."


def _usage_rows(conn: psycopg.Connection) -> list[tuple[str, int, int, Decimal]]:
    return [
        (model, input_tokens, output_tokens, cost)
        for model, input_tokens, output_tokens, cost in conn.execute(
            "SELECT model, input_tokens, output_tokens, cost FROM usage_logs"
            " WHERE session_id = %s ORDER BY created_at, id",
            (SESSION_ID,),
        ).fetchall()
    ]


def _spend(conn: psycopg.Connection, input_tokens: int, output_tokens: int) -> None:
    record_usage(conn, UUID(SESSION_ID), LLMResponse("", input_tokens, output_tokens, MODEL))


def test_session_over_the_limit_gets_429_without_calling_the_llm(
    client: TestClient, committed_conn: psycopg.Connection
) -> None:
    _spend(committed_conn, input_tokens=0, output_tokens=240_000)  # 0,60 > 0,50
    llm = _use_llm([run_query(STATE_TOTALS), "Ok."])

    response = client.post("/api/ask", json={"session_id": SESSION_ID, "question": "?"})

    assert response.status_code == 429
    assert response.json() == {"detail": "session_cost_limit_reached"}
    assert llm.calls == [] and llm.json_calls == [] and llm.stream_calls == []
    assert len(_usage_rows(committed_conn)) == 1  # nada foi gravado


def test_session_exactly_at_the_limit_gets_429(
    client: TestClient, committed_conn: psycopg.Connection
) -> None:
    assert calculate_cost(MODEL, 0, 200_000) == SESSION_COST_LIMIT
    _spend(committed_conn, input_tokens=0, output_tokens=200_000)
    llm = _use_llm([run_query(STATE_TOTALS), "Ok."])

    response = client.post("/api/ask", json={"session_id": SESSION_ID, "question": "?"})

    assert response.status_code == 429
    assert llm.calls == []


def test_session_below_the_limit_is_answered(
    client: TestClient, committed_conn: psycopg.Connection
) -> None:
    _spend(committed_conn, input_tokens=0, output_tokens=199_999)  # 0,4999975
    _use_llm([run_query(STATE_TOTALS), "Ok."])

    events = _ask(client)

    assert _names(events)[-1] == "done"
    assert "error" not in _names(events)


def test_each_llm_call_becomes_one_row_and_usage_event_matches_their_sum(
    client: TestClient, committed_conn: psycopg.Connection
) -> None:
    llm = _use_llm(
        [
            LLMResponse("", 1_000, 50, MODEL, tool_calls=(run_query(STATE_TOTALS),)),
            LLMResponse("Clientes por estado.", 1_500, 20, MODEL),
        ],
        stream_script=[["SP ", "lidera."]],
    )
    llm.stream_usage = (800, 120)

    events = _ask(client, "Clientes por estado?")

    rows = _usage_rows(committed_conn)
    assert [(model, i, o) for model, i, o, _ in rows] == [
        (MODEL, 1_000, 50),
        (MODEL, 1_500, 20),
        (MODEL, 0, 0),
        (MODEL, 800, 120),
    ]
    usage = _payload(events, "usage")
    assert usage["input_tokens"] == sum(row[1] for row in rows) == 3_300
    assert usage["output_tokens"] == sum(row[2] for row in rows) == 190
    assert sum(row[3] for row in rows) == Decimal("0.001465")
    assert usage["cost"] == pytest.approx(0.001465)
    assert _names(events)[-2:] == ["usage", "done"]


def test_failed_question_still_records_the_calls_already_made(
    client: TestClient, committed_conn: psycopg.Connection
) -> None:
    failing = LLMResponse(
        "", 400, 10, MODEL, tool_calls=(run_query("SELECT coluna_inexistente FROM customers"),)
    )
    _use_llm([failing] * 3)

    events = _ask(client)

    assert len(_usage_rows(committed_conn)) == 3
    assert _payload(events, "usage")["input_tokens"] == 1_200
    assert _names(events) == ["error", "usage", "done"]


def test_model_without_price_fails_before_calling_the_llm(client: TestClient) -> None:
    settings = load_settings({**os.environ, "GEMINI_MODEL": "modelo-sem-preco"})
    app.dependency_overrides[get_settings] = lambda: settings
    llm = _use_llm([run_query(STATE_TOTALS), "Ok."])

    with pytest.raises(UnknownModelPriceError):
        client.post("/api/ask", json={"session_id": SESSION_ID, "question": "?"})

    assert llm.calls == []
