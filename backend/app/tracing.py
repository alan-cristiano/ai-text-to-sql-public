from collections.abc import Callable, Generator
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any, Protocol

import psycopg
from langfuse import (
    Evaluation,
    Langfuse,
    LangfuseGeneration,
    LangfuseSpan,
    propagate_attributes,
)

from app.agent import Executor
from app.config import Settings, get_settings
from app.llm import LLM, LLMResponse, Message, ToolResult, ToolSpec, UserMessage
from app.prompts import RemotePrompt
from app.sql_guard import QueryResult

PROMPT_FETCH_TIMEOUT_SECONDS = 2
_EPOCH = datetime(2000, 1, 1, tzinfo=UTC)  


@dataclass(frozen=True)
class DatasetItemSpec:

    id: str
    input: Any
    expected_output: Any
    metadata: dict[str, Any] | None = None


@dataclass(frozen=True)
class ExperimentSummary:
    url: str | None
    completed: int  


class Observation(Protocol):
    def span(self, name: str, *, input: Any = None) -> "Observation": ...

    def generation(self, name: str, *, input: Any = None) -> "Observation": ...

    def end(
        self,
        *,
        output: Any = None,
        model: str | None = None,
        usage: tuple[int, int] | None = None,  
        error: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None: ...


class Tracer(Protocol):
    def start_trace(self, name: str, *, session_id: str, input: Any) -> Observation: ...

    def get_prompt(self, name: str) -> RemotePrompt | None: ...

    def shutdown(self) -> None: ...


class NoopObservation:
    def span(self, name: str, *, input: Any = None) -> "NoopObservation":
        return self

    def generation(self, name: str, *, input: Any = None) -> "NoopObservation":
        return self

    def end(
        self,
        *,
        output: Any = None,
        model: str | None = None,
        usage: tuple[int, int] | None = None,
        error: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        pass


class NoopTracer:
    def start_trace(self, name: str, *, session_id: str, input: Any) -> NoopObservation:
        return NoopObservation()

    def get_prompt(self, name: str) -> RemotePrompt | None:
        return None  

    def shutdown(self) -> None:
        pass


class LangfuseObservation:
    def __init__(self, observation: LangfuseSpan | LangfuseGeneration, session_id: str) -> None:
        self._observation = observation
        self._session_id = session_id

    def span(self, name: str, *, input: Any = None) -> "LangfuseObservation":
        with propagate_attributes(session_id=self._session_id):
            child = self._observation.start_observation(name=name, as_type="span", input=input)
        return LangfuseObservation(child, self._session_id)

    def generation(self, name: str, *, input: Any = None) -> "LangfuseObservation":
        with propagate_attributes(session_id=self._session_id):
            child = self._observation.start_observation(
                name=name, as_type="generation", input=input
            )
        return LangfuseObservation(child, self._session_id)

    def end(
        self,
        *,
        output: Any = None,
        model: str | None = None,
        usage: tuple[int, int] | None = None,
        error: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        self._observation.update(
            output=output,
            model=model,
            usage_details={"input": usage[0], "output": usage[1]} if usage else None,
            level="ERROR" if error else None,
            status_message=error,
            metadata=metadata,
        )
        self._observation.end()


class LangfuseTracer:
    def __init__(self, client: Langfuse) -> None:
        self._client = client

    def start_trace(self, name: str, *, session_id: str, input: Any) -> LangfuseObservation:
        with propagate_attributes(session_id=session_id, trace_name=name):
            root = self._client.start_observation(name=name, as_type="span", input=input)
        return LangfuseObservation(root, session_id)

    def get_prompt(self, name: str) -> RemotePrompt:
        prompt = self._client.get_prompt(
            name,
            label="production",
            type="text",
            max_retries=0,
            fetch_timeout_seconds=PROMPT_FETCH_TIMEOUT_SECONDS,
        )
        return RemotePrompt(prompt.prompt, prompt.version)

    def create_prompt(self, name: str, text: str) -> int:
        created = self._client.create_prompt(
            name=name, prompt=text, labels=["production"], type="text"
        )
        return created.version


    def sync_dataset(self, name: str, items: list[DatasetItemSpec]) -> None:
        try:
            self._client.get_dataset(name)
        except Exception:
            self._client.create_dataset(name=name)
        for item in items:
            self._client.create_dataset_item(
                dataset_name=name,
                id=item.id,
                input=item.input,
                expected_output=item.expected_output,
                metadata=item.metadata,
            )

    def experiment_names(self, dataset_name: str) -> list[str]:
        dataset_id = self._client.api.datasets.get(dataset_name).id
        names: list[str] = []
        cursor: str | None = None
        while True:
            page = self._client.api.experiments.list(
                dataset_id=dataset_id, from_start_time=_EPOCH, cursor=cursor
            )
            names.extend(experiment.name for experiment in page.data)
            cursor = page.meta.cursor
            if not cursor or not page.data:
                return names

    def run_experiment(
        self,
        *,
        dataset_name: str,
        run_name: str,
        metadata: dict[str, Any],
        task: Callable[[Any], Any],
        item_score: tuple[str, Callable[[Any], float]],
        run_score: tuple[str, Callable[[], float]],
    ) -> ExperimentSummary:
     
        item_score_name, score_item = item_score
        run_score_name, score_run = run_score

        def run_task(*, item: Any, **_: Any) -> Any:
            return task(item.input)

        def evaluate_item(*, output: Any, **_: Any) -> Evaluation:
            return Evaluation(name=item_score_name, value=score_item(output))

        def evaluate_run(**_: Any) -> Evaluation:
            return Evaluation(name=run_score_name, value=score_run())

        result = self._client.get_dataset(dataset_name).run_experiment(
            name=run_name,
            run_name=run_name,
            task=run_task,
            evaluators=[evaluate_item],
            run_evaluators=[evaluate_run],
            max_concurrency=1,  
            metadata=metadata,
        )
        return ExperimentSummary(url=result.experiment_url, completed=len(result.item_results))

    def shutdown(self) -> None:
        self._client.shutdown()  


def make_tracer(settings: Settings) -> Tracer:
    if not settings.langfuse_enabled:
        return NoopTracer()
    return LangfuseTracer(
        Langfuse(
            public_key=settings.langfuse_public_key,
            secret_key=settings.langfuse_secret_key,
            base_url=settings.langfuse_base_url,
        )
    )


@lru_cache
def get_tracer() -> Tracer:
    return make_tracer(get_settings())


class TracedLLM:

    def __init__(self, llm: LLM, parent: Observation) -> None:
        self._llm = llm
        self._parent = parent

    def generate(self, system: str, prompt: str) -> LLMResponse:
        return self._observe(
            "llm.generate",
            {"system": system, "prompt": prompt},
            lambda: self._llm.generate(system, prompt),
        )

    def generate_with_tools(
        self, system: str, messages: list[Message], tools: list[ToolSpec]
    ) -> LLMResponse:
        return self._observe(
            "llm.generate_with_tools",
            {
                "system": system,
                "messages": [_message_json(message) for message in messages],
                "tools": [tool.name for tool in tools],
            },
            lambda: self._llm.generate_with_tools(system, messages, tools),
        )

    def generate_json(self, system: str, prompt: str, schema: dict[str, Any]) -> LLMResponse:
        return self._observe(
            "llm.generate_json",
            {"system": system, "prompt": prompt},
            lambda: self._llm.generate_json(system, prompt, schema),
        )

    def generate_stream(self, system: str, prompt: str) -> Generator[str, None, LLMResponse]:
        generation = self._parent.generation(
            "llm.generate_stream", input={"system": system, "prompt": prompt}
        )
        response: LLMResponse | None = None
        error = "stream interrompido antes do fim"  
        try:
            response = yield from self._llm.generate_stream(system, prompt)
            return response
        except Exception as caught:
            error = str(caught)
            raise
        finally:
            if response is not None:
                generation.end(
                    output=response.text,
                    model=response.model,
                    usage=(response.input_tokens, response.output_tokens),
                )
            else:
                generation.end(error=error)

    def _observe(self, name: str, input: Any, call: Callable[[], LLMResponse]) -> LLMResponse:
        generation = self._parent.generation(name, input=input)
        try:
            response = call()
        except Exception as error:
            generation.end(error=str(error))
            raise
        generation.end(
            output=_response_json(response),
            model=response.model,
            usage=(response.input_tokens, response.output_tokens),
        )
        return response


def traced_executor(execute: Executor, parent: Observation) -> Executor:

    def run(conn: psycopg.Connection, sql: str) -> QueryResult:
        span = parent.span("sql", input={"sql": sql})
        try:
            result = execute(conn, sql)
        except Exception as error:
            span.end(error=str(error))
            raise
        span.end(
            output={
                "columns": result.columns,
                "row_count": len(result.rows),
                "truncated": result.truncated,
            }
        )
        return result

    return run


def _message_json(message: Message) -> dict[str, Any]:
    if isinstance(message, UserMessage):
        return {"role": "user", "text": message.text}
    if isinstance(message, ToolResult):
        return {"role": "tool", "name": message.name, "content": message.content}
    content = _response_json(message)
    if isinstance(content, str):  
        return {"role": "model", "text": content}
    return {"role": "model", **content}


def _response_json(response: LLMResponse) -> Any:
    if not response.tool_calls:
        return response.text
    return {
        "text": response.text,
        "tool_calls": [{"name": call.name, "args": call.args} for call in response.tool_calls],
    }
