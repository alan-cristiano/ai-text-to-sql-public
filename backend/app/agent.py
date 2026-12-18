import json
import logging
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any, Literal

import psycopg

from app.llm import (
    LLM,
    LLMError,
    LLMResponse,
    LLMUnavailable,
    Message,
    ToolCall,
    ToolResult,
    ToolSpec,
    UserMessage,
)
from app.prompts import (
    LOCAL_PROMPTS,
    USE_TOOL_REMINDER,
    Prompt,
    build_explanation_prompt,
)
from app.sql_guard import (
    MAX_ROWS,
    QueryResult,
    SqlExecutionError,
    SqlRejected,
    execute_readonly,
    validate_select,
)

log = logging.getLogger(__name__)

MAX_FAILURES = 3  # tentativas de SQL que falharam (guard, banco ou resposta sem tool)
MAX_LLM_CALLS = 5  # teto total de chamadas ao LLM por pergunta
EXPLANATION_SAMPLE_ROWS = 20  # linhas enviadas para a explicação (o total vai à parte)

RUN_QUERY = ToolSpec(
    name="run_query",
    description=(
        "Executa um único SELECT no banco de vendas (PostgreSQL, somente leitura) e devolve "
        "colunas e linhas (no máximo 200) ou a mensagem de erro."
    ),
    parameters={
        "type": "object",
        "properties": {"sql": {"type": "string", "description": "Um único comando SELECT"}},
        "required": ["sql"],
    },
)


REFUSE = ToolSpec(
    name="refuse",
    description=(
        "Recusa a pergunta quando ela pede para alterar dados (inserir, atualizar, apagar, "
        "criar ou remover tabelas). Encerra a conversa."
    ),
    parameters={
        "type": "object",
        "properties": {"reason": {"type": "string", "description": "Motivo curto, em português"}},
        "required": ["reason"],
    },
)
DEFAULT_REFUSAL = "Pedido recusado: apenas leitura de dados é permitida."

Executor = Callable[[psycopg.Connection, str], QueryResult]

ErrorCode = Literal["sql_rejected", "sql_failed", "llm_unavailable", "internal"]


class AskError(Exception):
    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class AgentResult:
    sql: str  
    result: QueryResult
    responses: list[LLMResponse]  


def run_agent(
    question: str,
    llm: LLM,
    conn: psycopg.Connection,
    schema: str,
    *,
    execute: Executor = execute_readonly,
    prompt: Prompt = LOCAL_PROMPTS.agent,
) -> AgentResult:

    system = prompt.compile(schema=schema)
    messages: list[Message] = [UserMessage(question)]
    responses: list[LLMResponse] = []
    success: tuple[str, QueryResult] | None = None
    failures = 0

    log.info("pergunta: %r", question)
    for call_number in range(1, MAX_LLM_CALLS + 1):
        response = _call_llm(llm, system, messages)
        responses.append(response)
        messages.append(response)
        log.info(
            "#%d LLM -> texto=%r tools=%s",
            call_number,
            response.text,
            [(call.name, call.args) for call in response.tool_calls],
        )

        if not response.tool_calls:
            if success:
                log.info("fim: sucesso")
                return AgentResult(*success, responses)
            failures += 1
            if failures >= MAX_FAILURES:
                log.info("fim: sql_failed (LLM não chamou a tool)")
                raise AskError("sql_failed", "o LLM não chamou run_query")
            log.info("-> LLM: lembrete %r (falha %d/%d)", USE_TOOL_REMINDER, failures, MAX_FAILURES)
            messages.append(UserMessage(USE_TOOL_REMINDER))
            continue

        for call in response.tool_calls:
            if call.name == REFUSE.name:
                reason = call.args.get("reason")
                log.info("fim: recusa via refuse (sql_rejected)")
                raise AskError(
                    "sql_rejected",
                    reason if isinstance(reason, str) and reason else DEFAULT_REFUSAL,
                )
            try:
                sql, result = _run_tool(call, conn, execute)
            except AskError as error:
                messages.append(ToolResult(call.name, _untrusted({"error": error.message})))
                failures += 1
                log.info(
                    "-> LLM: erro %s (falha %d/%d): %s",
                    error.code,
                    failures,
                    MAX_FAILURES,
                    error.message,
                )
                if failures >= MAX_FAILURES:
                    log.info("fim: %s", error.code)
                    raise
                continue
            success = (sql, result)
            messages.append(ToolResult(call.name, _untrusted(_result_payload(result))))
            log.info("-> LLM: ok, %d linha(s), colunas=%s", len(result.rows), result.columns)

    if success:
        log.info("fim: teto de %d chamadas, vale o último sucesso", MAX_LLM_CALLS)
        return AgentResult(*success, responses)
    log.info("fim: sql_failed (teto de %d chamadas)", MAX_LLM_CALLS)
    raise AskError("sql_failed", f"limite de {MAX_LLM_CALLS} chamadas ao LLM atingido")


def explain(
    question: str,
    sql: str,
    result: QueryResult,
    llm: LLM,
    *,
    prompt: Prompt = LOCAL_PROMPTS.explanation,
) -> Iterator[str]:

    sample = {
        "columns": result.columns,
        "rows": [list(row) for row in result.rows[:EXPLANATION_SAMPLE_ROWS]],
    }
    user_prompt = build_explanation_prompt(
        question, sql, json.dumps(sample, ensure_ascii=False, default=str), len(result.rows)
    )
    try:
        yield from llm.generate_stream(prompt.compile(), user_prompt)
    except LLMUnavailable as error:
        raise AskError("llm_unavailable", str(error)) from error
    except LLMError as error:
        raise AskError("internal", str(error)) from error


def _call_llm(llm: LLM, system: str, messages: list[Message]) -> LLMResponse:
    try:
        return llm.generate_with_tools(system, messages, [RUN_QUERY, REFUSE])
    except LLMUnavailable as error:
        raise AskError("llm_unavailable", str(error)) from error
    except LLMError as error:
        raise AskError("internal", str(error)) from error


def _run_tool(
    call: ToolCall, conn: psycopg.Connection, execute: Executor
) -> tuple[str, QueryResult]:
    sql_arg = call.args.get("sql")
    if call.name != RUN_QUERY.name or not isinstance(sql_arg, str):
        raise AskError(
            "sql_failed", f"tool desconhecida ou sem 'sql': {call.name}; use run_query(sql)"
        )
    try:
        sql = validate_select(sql_arg)
    except SqlRejected as error:
        raise AskError("sql_rejected", f"SQL recusado: {error}") from error
    try:
        return sql, execute(conn, sql)
    except SqlExecutionError as error:
        raise AskError("sql_failed", str(error)) from error


def _result_payload(result: QueryResult) -> dict[str, Any]:
    return {
        "columns": result.columns,
        "rows": [list(row) for row in result.rows[:MAX_ROWS]],
        "truncated": result.truncated or len(result.rows) > MAX_ROWS,
    }


def _untrusted(payload: dict[str, Any]) -> str:
    body = json.dumps(payload, ensure_ascii=False, default=str)
    return f"<dados_nao_confiaveis>{body}</dados_nao_confiaveis>"
