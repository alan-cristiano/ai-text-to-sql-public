import ast
import json
import logging
import socket
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NoReturn
from uuid import uuid4

import pytest
from langfuse import Langfuse
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app import tracing
from app.agent import explain, run_agent
from app.config import Settings
from app.llm import LLMError, LLMResponse, LLMUnavailable, ToolCall, ToolSpec, UserMessage
from app.prompts import AGENT_PROMPT, LOCAL_PROMPTS, RemotePrompt, load_prompts
from app.sql_guard import QueryResult, SqlExecutionError
from app.tracing import LangfuseTracer, NoopTracer, TracedLLM, make_tracer, traced_executor
from tests.fakes import FakeLLM, RecordedObservation, RecordingTracer

SESSION_ID = "1f1c2a4e-3b3d-445a-9c5e-1d2b3a4c5e6f"
ROWS = QueryResult(columns=["state", "total"], rows=[("SP", 48), ("RJ", 30)], truncated=False)
DISABLED = Settings(database_url="x", readonly_database_url="y")
ENABLED = Settings(
    database_url="x",
    readonly_database_url="y",
    langfuse_enabled=True,
    langfuse_public_key="pk-lf-test",
    langfuse_secret_key="sk-lf-test",
    langfuse_base_url="https://us.cloud.langfuse.com",
)


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: Any, **kwargs: Any) -> NoReturn:
        raise AssertionError(f"tentativa de acesso à rede: {args}")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)


class UnusedConnection:
    def __getattr__(self, name: str) -> NoReturn:
        raise AssertionError(f"o banco não deveria ser usado (acessou {name!r})")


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


def _trace() -> RecordedObservation:
    return RecordingTracer().start_trace("pergunta", session_id=SESSION_ID, input={"q": "?"})


def test_only_tracing_module_imports_langfuse() -> None:
    app_dir = Path(__file__).resolve().parents[2] / "app"
    offenders = []
    for path in app_dir.rglob("*.py"):
        if path.name == "tracing.py":
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules = [node.module]
            if any(m == "langfuse" or m.startswith("langfuse.") for m in modules):
                offenders.append(path.name)

    assert offenders == []


def test_disabled_settings_give_noop_tracer_without_creating_langfuse_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbidden(**kwargs: Any) -> NoReturn:
        raise AssertionError("o cliente Langfuse não deveria ser criado")

    monkeypatch.setattr(tracing, "Langfuse", forbidden)

    assert isinstance(make_tracer(DISABLED), NoopTracer)


def test_enabled_settings_create_langfuse_client_with_keys_and_base_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created: list[dict[str, Any]] = []
    monkeypatch.setattr(tracing, "Langfuse", lambda **kwargs: created.append(kwargs))

    tracer = make_tracer(ENABLED)

    assert isinstance(tracer, LangfuseTracer)
    assert created == [
        {
            "public_key": "pk-lf-test",
            "secret_key": "sk-lf-test",
            "base_url": "https://us.cloud.langfuse.com",
        }
    ]


@pytest.mark.usefixtures("no_network")
def test_disabled_tracing_runs_the_instrumented_flow_without_network() -> None:
    tracer = make_tracer(DISABLED)
    trace = tracer.start_trace("pergunta", session_id=SESSION_ID, input={"q": "Por estado?"})
    llm = TracedLLM(FakeLLM([ToolCall("run_query", {"sql": "SELECT 1"}), "Pronto."]), trace)
    conn: Any = UnusedConnection()

    agent = run_agent(
        "Por estado?", llm, conn, "schema", execute=traced_executor(FakeExecutor([ROWS]), trace)
    )
    tokens = list(explain("Por estado?", agent.sql, agent.result, llm))
    trace.end(output={"sql": agent.sql})
    tracer.shutdown()

    assert agent.result == ROWS
    assert tokens  


TOOL = ToolSpec("run_query", "Executa SQL", {"type": "object"})


def test_traced_llm_records_one_generation_per_tool_call_with_model_and_usage() -> None:
    trace = _trace()
    call = ToolCall("run_query", {"sql": "SELECT 1"})
    inner = FakeLLM([LLMResponse("", 120, 15, "gemini-x", tool_calls=(call,))])

    response = TracedLLM(inner, trace).generate_with_tools("sistema", [UserMessage("?")], [TOOL])

    assert response.tool_calls == (call,)  # a resposta passa intacta
    [generation] = trace.children
    assert generation.kind == "generation"
    assert generation.name == "llm.generate_with_tools"
    assert generation.input == {
        "system": "sistema",
        "messages": [{"role": "user", "text": "?"}],
        "tools": ["run_query"],
    }
    assert generation.output == {
        "text": "",
        "tool_calls": [{"name": "run_query", "args": {"sql": "SELECT 1"}}],
    }
    assert generation.model == "gemini-x"
    assert generation.usage == (120, 15)
    assert generation.ended


def test_traced_llm_records_text_only_model_message_in_history() -> None:
    trace = _trace()
    previous = LLMResponse("não sei", 0, 0, "gemini-x")
    inner = FakeLLM(["ok"])

    TracedLLM(inner, trace).generate_with_tools(
        "sistema", [UserMessage("?"), previous, UserMessage("use a tool")], [TOOL]
    )

    [generation] = trace.children
    assert generation.input["messages"][1] == {"role": "model", "text": "não sei"}


def test_traced_llm_records_json_generation() -> None:
    trace = _trace()
    inner = FakeLLM([], json_script=['{"chart_type": "bar"}'])

    TracedLLM(inner, trace).generate_json("sistema", "dados", {"type": "object"})

    [generation] = trace.children
    assert generation.name == "llm.generate_json"
    assert generation.input == {"system": "sistema", "prompt": "dados"}
    assert generation.output == '{"chart_type": "bar"}'
    assert generation.model == "fake-model"


def test_traced_llm_records_stream_text_and_usage_after_last_token() -> None:
    trace = _trace()
    inner = FakeLLM([], stream_script=[["SP ", "lidera."]], stream_usage=(300, 12))
    stream = TracedLLM(inner, trace).generate_stream("sistema", "explique")

    assert next(stream) == "SP "
    [generation] = trace.children
    assert not generation.ended  

    assert list(stream) == ["lidera."]
    assert generation.name == "llm.generate_stream"
    assert generation.output == "SP lidera."
    assert generation.usage == (300, 12)
    assert generation.ended


def test_traced_llm_records_error_and_reraises() -> None:
    trace = _trace()
    inner = FakeLLM([LLMUnavailable("caiu")])

    with pytest.raises(LLMUnavailable):
        TracedLLM(inner, trace).generate_with_tools("s", [UserMessage("?")], [TOOL])

    [generation] = trace.children
    assert generation.error == "caiu"
    assert generation.ended


def test_traced_llm_records_error_mid_stream_and_reraises() -> None:
    trace = _trace()
    inner = FakeLLM([], stream_script=[["SP ", LLMError("quebrou")]])

    with pytest.raises(LLMError):
        list(TracedLLM(inner, trace).generate_stream("s", "p"))

    [generation] = trace.children
    assert generation.error == "quebrou"
    assert generation.ended


def test_traced_llm_closes_generation_when_stream_is_abandoned() -> None:
    trace = _trace()
    stream = TracedLLM(FakeLLM([], stream_script=[["a", "b"]]), trace).generate_stream("s", "p")
    next(stream)

    stream.close()

    [generation] = trace.children
    assert generation.ended
    assert generation.error == "stream interrompido antes do fim"


def test_traced_executor_records_sql_span_with_result_summary() -> None:
    trace = _trace()
    execute = traced_executor(FakeExecutor([ROWS]), trace)

    result = execute(UnusedConnection(), "SELECT state, total FROM t LIMIT 200")  # type: ignore[arg-type]

    assert result == ROWS
    [span] = trace.children
    assert span.kind == "span"
    assert span.name == "sql"
    assert span.input == {"sql": "SELECT state, total FROM t LIMIT 200"}
    assert span.output == {"columns": ["state", "total"], "row_count": 2, "truncated": False}
    assert span.ended


def test_traced_executor_records_database_error_and_reraises() -> None:
    trace = _trace()
    execute = traced_executor(FakeExecutor([SqlExecutionError("coluna não existe")]), trace)

    with pytest.raises(SqlExecutionError):
        execute(UnusedConnection(), "SELECT x FROM t")  

    [span] = trace.children
    assert span.error == "coluna não existe"
    assert span.ended


@pytest.fixture
def exported(no_network: None) -> Iterator[tuple[LangfuseTracer, InMemorySpanExporter]]:
    exporter = InMemorySpanExporter()
    client = Langfuse(
        public_key=f"pk-lf-{uuid4()}",
        secret_key="sk-lf-unit",
        base_url="http://localhost:1",
        span_exporter=exporter,
        tracer_provider=TracerProvider(),
    )
    tracer = LangfuseTracer(client)
    yield tracer, exporter
    tracer.shutdown()


def _spans(exporter: InMemorySpanExporter) -> dict[str, ReadableSpan]:
    return {span.name: span for span in exporter.get_finished_spans()}


def test_langfuse_tracer_puts_session_id_on_trace_and_every_child(
    exported: tuple[LangfuseTracer, InMemorySpanExporter],
) -> None:
    tracer, exporter = exported

    def explanation() -> Iterator[str]:
        yield "antes"
        generation = trace.generation("llm.generate_stream", input={"prompt": "p"})
        generation.end(output="texto", model="gemini-x", usage=(30, 4))

    trace = tracer.start_trace("pergunta", session_id=SESSION_ID, input={"q": "?"})
    trace.span("sql", input={"sql": "SELECT 1"}).end(output={"row_count": 1})
    list(explanation())
    trace.end(output={"sql": "SELECT 1"})
    tracer.shutdown()

    spans = _spans(exporter)
    assert set(spans) == {"pergunta", "sql", "llm.generate_stream"}
    for span in spans.values():
        assert span.attributes is not None
        assert span.attributes["session.id"] == SESSION_ID
    root = spans["pergunta"]
    assert spans["sql"].parent is not None
    assert spans["sql"].parent.span_id == root.context.span_id
    assert spans["llm.generate_stream"].parent is not None
    assert spans["llm.generate_stream"].parent.span_id == root.context.span_id


def test_langfuse_tracer_records_generation_model_and_usage(
    exported: tuple[LangfuseTracer, InMemorySpanExporter],
) -> None:
    tracer, exporter = exported

    trace = tracer.start_trace("pergunta", session_id=SESSION_ID, input={"q": "?"})
    trace.generation("llm.generate_json", input={"prompt": "p"}).end(
        output="{}", model="gemini-x", usage=(30, 4)
    )
    trace.end()
    tracer.shutdown()

    attributes = _spans(exporter)["llm.generate_json"].attributes
    assert attributes is not None
    assert attributes["langfuse.observation.type"] == "generation"
    assert attributes["langfuse.observation.model.name"] == "gemini-x"
    usage = attributes["langfuse.observation.usage_details"]
    assert isinstance(usage, str)
    assert json.loads(usage) == {"input": 30, "output": 4}


def test_langfuse_tracer_marks_errors(
    exported: tuple[LangfuseTracer, InMemorySpanExporter],
) -> None:
    tracer, exporter = exported

    trace = tracer.start_trace("pergunta", session_id=SESSION_ID, input={"q": "?"})
    trace.span("sql", input={"sql": "SELECT x"}).end(error="coluna não existe")
    trace.end()
    tracer.shutdown()

    attributes = _spans(exporter)["sql"].attributes
    assert attributes is not None
    assert attributes["langfuse.observation.level"] == "ERROR"
    assert attributes["langfuse.observation.status_message"] == "coluna não existe"


def test_langfuse_tracer_records_metadata_on_end(
    exported: tuple[LangfuseTracer, InMemorySpanExporter],
) -> None:
    tracer, exporter = exported

    trace = tracer.start_trace("pergunta", session_id=SESSION_ID, input={"q": "?"})
    trace.end(metadata={"prompts": {"sql-agent": 3, "chart": "local"}})
    tracer.shutdown()

    attributes = _spans(exporter)["pergunta"].attributes
    assert attributes is not None
    prompts = attributes["langfuse.observation.metadata.prompts"]
    assert isinstance(prompts, str)
    assert json.loads(prompts) == {"sql-agent": 3, "chart": "local"}


@pytest.mark.usefixtures("no_network")
def test_noop_tracer_has_no_prompts() -> None:
    assert NoopTracer().get_prompt(AGENT_PROMPT) is None
    assert load_prompts(NoopTracer()) == LOCAL_PROMPTS


@dataclass
class StubPromptClient:

    prompt: str
    version: int


@dataclass
class StubLangfuse:

    calls: list[dict[str, Any]] = field(default_factory=list)

    def get_prompt(self, name: str, **kwargs: Any) -> StubPromptClient:
        self.calls.append({"name": name, **kwargs})
        return StubPromptClient(f"{name} v7 {{{{schema}}}}", 7)

    def create_prompt(self, **kwargs: Any) -> StubPromptClient:
        self.calls.append(kwargs)
        return StubPromptClient(kwargs["prompt"], 8)


def test_langfuse_tracer_fetches_production_text_prompt_with_short_timeout() -> None:
    client = StubLangfuse()
    tracer = LangfuseTracer(client) 

    prompt = tracer.get_prompt(AGENT_PROMPT)

    assert prompt == RemotePrompt("sql-agent v7 {{schema}}", 7)
    [call] = client.calls
    assert call["name"] == AGENT_PROMPT
    assert call["label"] == "production"
    assert call["type"] == "text"
    assert call["max_retries"] == 0 
    assert call["fetch_timeout_seconds"] <= 3


def test_langfuse_unreachable_falls_back_to_local_prompts_with_warning(
    exported: tuple[LangfuseTracer, InMemorySpanExporter],
    caplog: pytest.LogCaptureFixture,
) -> None:
    tracer, _ = exported  

    with caplog.at_level(logging.WARNING, logger="app.prompts"):
        prompts = load_prompts(tracer)

    assert prompts == LOCAL_PROMPTS
    assert any(AGENT_PROMPT in record.getMessage() for record in caplog.records)


def test_langfuse_tracer_creates_text_prompt_labeled_production() -> None:
    client = StubLangfuse()
    tracer = LangfuseTracer(client) 

    version = tracer.create_prompt(AGENT_PROMPT, "texto {{schema}}")

    assert version == 8
    assert client.calls == [
        {
            "name": AGENT_PROMPT,
            "prompt": "texto {{schema}}",
            "labels": ["production"],
            "type": "text",
        }
    ]
