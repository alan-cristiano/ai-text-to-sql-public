from collections.abc import Generator
from dataclasses import dataclass, field
from typing import Any, Literal

from app.llm import LLMResponse, Message, ToolCall, ToolSpec
from app.prompts import RemotePrompt

NO_CHART_JSON = '{"chart_type": "none", "x": "", "y": ""}'
DEFAULT_EXPLANATION: list[str | Exception] = ["Explicação ", "do resultado."]


@dataclass(frozen=True)
class LLMCall:
    system: str
    prompt: str = ""
    messages: tuple[Message, ...] = ()
    tools: tuple[str, ...] = () 


@dataclass
class FakeLLM:
    script: list[str | ToolCall | LLMResponse | Exception]
    json_script: list[str | Exception] = field(default_factory=list)
    stream_script: list[list[str | Exception]] = field(default_factory=list)
    stream_usage: tuple[int, int] = (0, 0)  
    model: str = "fake-model"
    calls: list[LLMCall] = field(default_factory=list)
    json_calls: list[LLMCall] = field(default_factory=list)
    stream_calls: list[LLMCall] = field(default_factory=list)

    def generate(self, system: str, prompt: str) -> LLMResponse:
        self.calls.append(LLMCall(system, prompt))
        return self._next()

    def generate_with_tools(
        self, system: str, messages: list[Message], tools: list[ToolSpec]
    ) -> LLMResponse:
        self.calls.append(
            LLMCall(system, messages=tuple(messages), tools=tuple(tool.name for tool in tools))
        )
        return self._next()

    def generate_json(self, system: str, prompt: str, schema: dict[str, Any]) -> LLMResponse:
        self.json_calls.append(LLMCall(system, prompt))
        item = self.json_script.pop(0) if self.json_script else NO_CHART_JSON
        if isinstance(item, Exception):
            raise item
        return LLMResponse(text=item, input_tokens=0, output_tokens=0, model=self.model)

    def generate_stream(self, system: str, prompt: str) -> Generator[str, None, LLMResponse]:
        self.stream_calls.append(LLMCall(system, prompt))
        tokens = self.stream_script.pop(0) if self.stream_script else DEFAULT_EXPLANATION
        texts: list[str] = []
        for token in tokens:
            if isinstance(token, Exception):
                raise token
            texts.append(token)
            yield token
        input_tokens, output_tokens = self.stream_usage
        return LLMResponse("".join(texts), input_tokens, output_tokens, self.model)

    def _next(self) -> LLMResponse:
        if not self.script:
            raise AssertionError("FakeLLM: roteiro esgotado, chamada inesperada")
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        if isinstance(item, LLMResponse):
            return item
        if isinstance(item, ToolCall):
            return LLMResponse(
                text="", input_tokens=0, output_tokens=0, model=self.model, tool_calls=(item,)
            )
        return LLMResponse(text=item, input_tokens=0, output_tokens=0, model=self.model)


@dataclass
class RecordedObservation:

    name: str
    kind: Literal["trace", "span", "generation"]
    input: Any = None
    session_id: str | None = None
    output: Any = None
    model: str | None = None
    usage: tuple[int, int] | None = None
    error: str | None = None
    metadata: dict[str, Any] | None = None
    ended: bool = False
    children: list["RecordedObservation"] = field(default_factory=list)

    def span(self, name: str, *, input: Any = None) -> "RecordedObservation":
        return self._child(name, "span", input)

    def generation(self, name: str, *, input: Any = None) -> "RecordedObservation":
        return self._child(name, "generation", input)

    def end(
        self,
        *,
        output: Any = None,
        model: str | None = None,
        usage: tuple[int, int] | None = None,
        error: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        if self.ended:
            raise AssertionError(f"observação {self.name!r} encerrada duas vezes")
        self.output, self.model, self.usage, self.error = output, model, usage, error
        self.metadata = metadata
        self.ended = True

    def _child(
        self, name: str, kind: Literal["span", "generation"], input: Any
    ) -> "RecordedObservation":
        child = RecordedObservation(name, kind, input, self.session_id)
        self.children.append(child)
        return child


@dataclass
class RecordingTracer:

    traces: list[RecordedObservation] = field(default_factory=list)
    prompts: dict[str, RemotePrompt] = field(default_factory=dict)
    shut_down: bool = False

    def start_trace(self, name: str, *, session_id: str, input: Any) -> RecordedObservation:
        trace = RecordedObservation(name, "trace", input, session_id)
        self.traces.append(trace)
        return trace

    def get_prompt(self, name: str) -> RemotePrompt | None:
        return self.prompts.get(name)

    def shutdown(self) -> None:
        self.shut_down = True
