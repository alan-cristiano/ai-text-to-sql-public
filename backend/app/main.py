import json
import logging
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from dataclasses import asdict
from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID

import psycopg
from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.agent import AskError, explain, run_agent
from app.chart import choose_chart
from app.config import Settings, get_settings
from app.costs import (
    SESSION_COST_LIMIT,
    MeteredLLM,
    calculate_cost,
    record_usage,
    session_calls,
    session_total,
    total_usage,
)
from app.llm import LLM, GeminiLLM, LLMResponse
from app.prompts import load_prompts
from app.schema import get_schema_text
from app.sql_guard import execute_readonly, json_rows
from app.tracing import TracedLLM, Tracer, get_tracer, traced_executor

FRONTEND_ORIGIN = "http://localhost:3000"

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    logging.basicConfig(format="%(levelname)s:     %(name)s: %(message)s")
    logging.getLogger("app").setLevel(logging.INFO)
    get_settings()  
    yield
    get_tracer().shutdown()  


app = FastAPI(title="Text-to-SQL API", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[FRONTEND_ORIGIN],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)


@app.get("/api/health")
def health(settings: Annotated[Settings, Depends(get_settings)]) -> dict[str, str]:
    try:
        with psycopg.connect(settings.database_url, connect_timeout=3) as conn:
            conn.execute("SELECT 1")
    except psycopg.Error as error:
        raise HTTPException(status_code=503, detail="database_unavailable") from error
    return {"status": "ok"}


@app.get("/api/sessions/{session_id}/costs")
def session_costs(
    session_id: UUID, settings: Annotated[Settings, Depends(get_settings)]
) -> dict[str, Any]:
    with psycopg.connect(settings.database_url) as conn:
        calls = session_calls(conn, session_id)
    return {
        "session_id": str(session_id),
        "total_cost": float(sum((call.cost for call in calls), Decimal(0))),
        "limit": float(SESSION_COST_LIMIT),
        "calls": [
            {
                "model": call.model,
                "input_tokens": call.input_tokens,
                "output_tokens": call.output_tokens,
                "cost": float(call.cost),
                "created_at": call.created_at.isoformat(),
            }
            for call in calls
        ],
    }


class AskRequest(BaseModel):
    session_id: UUID
    question: str = Field(min_length=1, max_length=500)


def get_llm(settings: Annotated[Settings, Depends(get_settings)]) -> LLM:
    return GeminiLLM(settings.gemini_api_key, settings.gemini_model)


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@app.post("/api/ask")
def ask(
    request: AskRequest,
    llm: Annotated[LLM, Depends(get_llm)],
    settings: Annotated[Settings, Depends(get_settings)],
    tracer: Annotated[Tracer, Depends(get_tracer)],
) -> StreamingResponse:
    calculate_cost(settings.gemini_model, 0, 0)
    with psycopg.connect(settings.database_url) as conn:
        if session_total(conn, request.session_id) >= SESSION_COST_LIMIT:
            raise HTTPException(status_code=429, detail="session_cost_limit_reached")
    return StreamingResponse(
        _ask_events(request.question, request.session_id, llm, settings, tracer),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache"},
    )


def _ask_events(
    question: str, session_id: UUID, llm: LLM, settings: Settings, tracer: Tracer
) -> Iterator[str]:
    trace = tracer.start_trace("pergunta", session_id=str(session_id), input={"question": question})
    metered = MeteredLLM(TracedLLM(llm, trace))
    llm = metered
    prompts = load_prompts(tracer)
    output: dict[str, Any] = {}
    error: str | None = "stream interrompido antes do fim"  
    try:
        with psycopg.connect(settings.readonly_database_url, autocommit=True) as conn:
            execute = traced_executor(execute_readonly, trace)
            agent = run_agent(
                question, llm, conn, get_schema_text(conn), execute=execute, prompt=prompts.agent
            )
        result = agent.result
        output = {"sql": agent.sql, "row_count": len(result.rows)}
        yield _sse("sql", {"sql": agent.sql})
        yield _sse(
            "rows",
            {
                "columns": result.columns,
                "rows": json_rows(result),
                "truncated": result.truncated,
            },
        )
        chart, _ = choose_chart(question, result, llm, prompt=prompts.chart)
        output["chart_type"] = chart.chart_type
        yield _sse("chart", asdict(chart))
        for text in explain(question, agent.sql, result, llm, prompt=prompts.explanation):
            yield _sse("token", {"text": text})
        error = None
    except AskError as ask_error:
        error = f"{ask_error.code}: {ask_error.message}"
        yield _sse("error", {"code": ask_error.code, "message": ask_error.message})
    except Exception as unexpected:
        log.exception("erro inesperado em /api/ask")
        error = f"internal: {unexpected}"
        yield _sse("error", {"code": "internal", "message": "erro interno"})
    finally:
        trace.end(output=output or None, error=error, metadata={"prompts": prompts.versions()})
        _record_usage(settings.database_url, session_id, metered.responses)
    usage = total_usage(metered.responses)
    yield _sse(
        "usage",
        {
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
            "cost": float(usage.cost),
        },
    )
    yield _sse("done", {})


def _record_usage(database_url: str, session_id: UUID, responses: list[LLMResponse]) -> None:
    if not responses:
        return
    try:
        with psycopg.connect(database_url) as conn:
            for response in responses:
                record_usage(conn, session_id, response)
    except Exception:
        log.exception("falha ao gravar usage_logs da sessão %s", session_id)
