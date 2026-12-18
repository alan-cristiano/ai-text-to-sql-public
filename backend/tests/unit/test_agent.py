import json
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, NoReturn

import pytest

from app.agent import (
    EXPLANATION_SAMPLE_ROWS,
    MAX_LLM_CALLS,
    AgentResult,
    AskError,
    explain,
    run_agent,
)
from app.llm import LLMError, LLMUnavailable, ToolCall, ToolResult, UserMessage
from app.prompts import AGENT_PROMPT, EXPLANATION_PROMPT, LOCAL_PROMPTS, Prompt
from app.sql_guard import MAX_ROWS, QueryResult, SqlExecutionError
from tests.fakes import FakeLLM

SCHEMA = "customers: clientes\n  id integer PK"


class UnusedConnection:

    def __getattr__(self, name: str) -> NoReturn:
        raise AssertionError(f"o banco não deveria ser usado (acessou {name!r})")


def run_query(sql: str) -> ToolCall:
    return ToolCall(name="run_query", args={"sql": sql})


@dataclass
class FakeExecutor:

    script: list[QueryResult | Exception]
    executed: list[str] = field(default_factory=list)

    def __call__(self, conn: Any, sql: str) -> QueryResult:
        self.executed.append(sql)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


SP_ROWS = QueryResult(columns=["state", "total"], rows=[("SP", 48)], truncated=False)


def _run(llm: FakeLLM, executor: FakeExecutor | None = None) -> AgentResult:
    conn: Any = UnusedConnection()
    return run_agent(
        "Clientes por estado?", llm, conn, SCHEMA, execute=executor or FakeExecutor([])
    )


def _tool_results(llm: FakeLLM) -> list[ToolResult]:
    return [m for m in llm.calls[-1].messages if isinstance(m, ToolResult)]


def test_agent_succeeds_on_first_try() -> None:
    llm = FakeLLM(
        [run_query("SELECT state, COUNT(*) AS total FROM customers GROUP BY state"), "Ok."]
    )
    executor = FakeExecutor([SP_ROWS])

    result = _run(llm, executor)

    assert result.sql == executor.executed[0]
    assert "LIMIT 200" in result.sql
    assert result.result == SP_ROWS
    assert len(result.responses) == 2


def test_agent_sends_question_schema_and_tool_to_llm() -> None:
    llm = FakeLLM([run_query("SELECT 1"), "Ok."])

    _run(llm, FakeExecutor([SP_ROWS]))

    assert llm.calls[0].messages == (UserMessage("Clientes por estado?"),)
    assert SCHEMA in llm.calls[0].system
    assert "run_query" in llm.calls[0].system


def test_agent_returns_result_to_llm_as_delimited_untrusted_data() -> None:
    llm = FakeLLM([run_query("SELECT state FROM customers"), "Ok."])

    _run(llm, FakeExecutor([SP_ROWS]))

    [tool_result] = _tool_results(llm)
    assert tool_result.name == "run_query"
    assert tool_result.content.startswith("<dados_nao_confiaveis>")
    assert tool_result.content.endswith("</dados_nao_confiaveis>")
    assert '"SP"' in tool_result.content


def test_agent_corrects_after_database_error() -> None:
    llm = FakeLLM(
        [
            run_query("SELECT estado FROM customers"),
            run_query("SELECT state FROM customers"),
            "Ok.",
        ]
    )
    executor = FakeExecutor(
        [SqlExecutionError('erro do banco: column "estado" does not exist'), SP_ROWS]
    )

    result = _run(llm, executor)

    assert "state" in result.sql and "estado" not in result.sql
    first_error = _tool_results(llm)[0]
    assert 'column \\"estado\\" does not exist' in first_error.content
    assert first_error.content.startswith("<dados_nao_confiaveis>")


def test_agent_gives_up_after_three_failures_with_sql_failed() -> None:
    llm = FakeLLM([run_query("SELECT a FROM customers")] * 3)
    executor = FakeExecutor([SqlExecutionError("erro do banco: x")] * 3)

    with pytest.raises(AskError) as caught:
        _run(llm, executor)

    assert caught.value.code == "sql_failed"
    assert len(llm.calls) == 3
    assert llm.script == []


def test_rejected_sql_counts_as_attempt_and_message_goes_back_to_llm() -> None:
    llm = FakeLLM([run_query("DELETE FROM orders"), run_query("SELECT id FROM orders"), "Ok."])
    executor = FakeExecutor([SP_ROWS])

    result = _run(llm, executor)

    assert executor.executed == [result.sql]
    rejection = _tool_results(llm)[0]
    assert "SELECT" in rejection.content
    assert rejection.content.startswith("<dados_nao_confiaveis>")


def test_three_rejections_raise_sql_rejected_without_touching_database() -> None:
    llm = FakeLLM([run_query("DELETE FROM orders")] * 3)
    executor = FakeExecutor([])

    with pytest.raises(AskError) as caught:
        _run(llm, executor)

    assert caught.value.code == "sql_rejected"
    assert executor.executed == []


def test_last_failure_decides_error_code() -> None:
    llm = FakeLLM(
        [
            run_query("DELETE FROM orders"),
            run_query("DELETE FROM orders"),
            run_query("SELECT x FROM orders"),
        ]
    )
    executor = FakeExecutor([SqlExecutionError("erro do banco: x")])

    with pytest.raises(AskError) as caught:
        _run(llm, executor)

    assert caught.value.code == "sql_failed"


def refuse(reason: str) -> ToolCall:
    return ToolCall(name="refuse", args={"reason": reason})


def test_agent_declares_run_query_and_refuse_tools() -> None:
    llm = FakeLLM([run_query("SELECT 1"), "Ok."])

    _run(llm, FakeExecutor([SP_ROWS]))

    assert llm.calls[0].tools == ("run_query", "refuse")
    assert "refuse" in llm.calls[0].system


def test_refuse_ends_with_sql_rejected_and_reason_without_touching_database() -> None:
    llm = FakeLLM([refuse("Só posso consultar dados, não apagá-los.")])
    executor = FakeExecutor([])

    with pytest.raises(AskError) as caught:
        _run(llm, executor)

    assert caught.value.code == "sql_rejected"
    assert caught.value.message == "Só posso consultar dados, não apagá-los."
    assert len(llm.calls) == 1
    assert executor.executed == []


def test_refuse_after_guard_rejection_ends_with_sql_rejected() -> None:
    llm = FakeLLM([run_query("DELETE FROM orders"), refuse("Não posso apagar dados.")])
    executor = FakeExecutor([])

    with pytest.raises(AskError) as caught:
        _run(llm, executor)

    assert caught.value.code == "sql_rejected"
    assert executor.executed == []


def test_refuse_without_reason_uses_default_message() -> None:
    llm = FakeLLM([ToolCall(name="refuse", args={})])

    with pytest.raises(AskError) as caught:
        _run(llm)

    assert caught.value.code == "sql_rejected"
    assert caught.value.message


def test_text_without_tool_call_counts_as_failure_and_nudges_llm() -> None:
    llm = FakeLLM(["SELECT state FROM customers", run_query("SELECT state FROM customers"), "Ok."])

    result = _run(llm, FakeExecutor([SP_ROWS]))

    assert result.result == SP_ROWS
    nudge = llm.calls[1].messages[-1]
    assert isinstance(nudge, UserMessage)
    assert "run_query" in nudge.text


def test_three_answers_without_tool_call_raise_sql_failed() -> None:
    llm = FakeLLM(["não sei", "não sei", "não sei"])

    with pytest.raises(AskError) as caught:
        _run(llm)

    assert caught.value.code == "sql_failed"


def test_unknown_tool_counts_as_failure() -> None:
    llm = FakeLLM([ToolCall(name="drop_all", args={}), run_query("SELECT 1"), "Ok."])

    _run(llm, FakeExecutor([SP_ROWS]))

    assert "drop_all" in _tool_results(llm)[0].content


def test_llm_never_receives_more_than_max_rows() -> None:
    many = QueryResult(columns=["id"], rows=[(i,) for i in range(500)], truncated=True)
    llm = FakeLLM([run_query("SELECT id FROM customers"), "Ok."])

    _run(llm, FakeExecutor([many]))

    payload = _tool_results(llm)[0].content.removeprefix("<dados_nao_confiaveis>")
    data = json.loads(payload.removesuffix("</dados_nao_confiaveis>"))
    assert len(data["rows"]) == MAX_ROWS
    assert data["truncated"] is True


def test_llm_receives_dates_and_decimals_as_text() -> None:
    rows = QueryResult(
        columns=["dia", "total"], rows=[(date(2025, 1, 2), Decimal("10.50"))], truncated=False
    )
    llm = FakeLLM([run_query("SELECT 1"), "Ok."])

    _run(llm, FakeExecutor([rows]))

    assert '["2025-01-02", "10.50"]' in _tool_results(llm)[0].content


def test_agent_stops_at_call_limit_and_returns_last_success() -> None:
    llm = FakeLLM([run_query("SELECT 1")] * MAX_LLM_CALLS)
    second = QueryResult(columns=["n"], rows=[(2,)], truncated=False)
    script: list[QueryResult | Exception] = [*([SP_ROWS] * (MAX_LLM_CALLS - 1)), second]
    executor = FakeExecutor(script)

    result = _run(llm, executor)

    assert result.result == second
    assert len(llm.calls) == MAX_LLM_CALLS


def test_agent_maps_llm_unavailable() -> None:
    llm = FakeLLM([LLMUnavailable("429 três vezes")])

    with pytest.raises(AskError) as caught:
        _run(llm)

    assert caught.value.code == "llm_unavailable"


def test_agent_maps_non_transient_llm_error_to_internal() -> None:
    llm = FakeLLM([run_query("SELECT 1"), LLMError("chave inválida")])

    with pytest.raises(AskError) as caught:
        _run(llm, FakeExecutor([SP_ROWS]))

    assert caught.value.code == "internal"


def test_explain_streams_tokens_from_llm() -> None:
    llm = FakeLLM([], stream_script=[["SP lidera ", "com 48 clientes."]])

    tokens = list(explain("Clientes por estado?", "SELECT state ...", SP_ROWS, llm))

    assert tokens == ["SP lidera ", "com 48 clientes."]


def test_explain_sends_question_sql_and_sample_as_untrusted_data() -> None:
    many = QueryResult(
        columns=["n"], rows=[(i,) for i in range(EXPLANATION_SAMPLE_ROWS + 5)], truncated=False
    )
    llm = FakeLLM([])

    list(explain("Quantos?", "SELECT n FROM t LIMIT 200", many, llm))

    prompt = llm.stream_calls[0].prompt
    assert "<dados_nao_confiaveis>Quantos?</dados_nao_confiaveis>" in prompt
    assert "SELECT n FROM t LIMIT 200" in prompt
    assert f"[{EXPLANATION_SAMPLE_ROWS - 1}]" in prompt  
    assert f"[{EXPLANATION_SAMPLE_ROWS}]" not in prompt  
    assert f"{EXPLANATION_SAMPLE_ROWS + 5} linha(s)" in prompt  


@pytest.mark.parametrize(
    ("error", "code"),
    [(LLMUnavailable("caiu"), "llm_unavailable"), (LLMError("400"), "internal")],
    ids=["indisponivel", "recusado"],
)
def test_explain_maps_llm_failure_mid_stream(error: Exception, code: str) -> None:
    llm = FakeLLM([], stream_script=[["SP ", error]])
    received: list[str] = []

    with pytest.raises(AskError) as caught:
        for token in explain("?", "SELECT 1", SP_ROWS, llm):
            received.append(token)

    assert received == ["SP "]
    assert caught.value.code == code


def test_agent_uses_given_system_prompt_with_schema() -> None:
    llm = FakeLLM([run_query("SELECT state FROM customers"), "Ok."])
    conn: Any = UnusedConnection()
    prompt = Prompt(AGENT_PROMPT, "Prompt v9. Schema:\n{{schema}}", version=9)

    run_agent("?", llm, conn, SCHEMA, execute=FakeExecutor([SP_ROWS]), prompt=prompt)

    assert llm.calls[0].system == f"Prompt v9. Schema:\n{SCHEMA}"


def test_agent_defaults_to_local_prompt() -> None:
    llm = FakeLLM([run_query("SELECT state FROM customers"), "Ok."])

    _run(llm, FakeExecutor([SP_ROWS]))

    assert llm.calls[0].system == LOCAL_PROMPTS.agent.compile(schema=SCHEMA)


def test_explain_uses_given_system_prompt() -> None:
    llm = FakeLLM([])
    prompt = Prompt(EXPLANATION_PROMPT, "Explique v4.", version=4)

    list(explain("?", "SELECT 1", SP_ROWS, llm, prompt=prompt))

    assert llm.stream_calls[0].system == "Explique v4."
