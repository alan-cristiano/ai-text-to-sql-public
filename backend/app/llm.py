import itertools
import random
import time
from collections.abc import Callable, Generator, Iterator
from dataclasses import dataclass
from typing import Any, Protocol

import httpx2
from google import genai
from google.genai import errors, types

from app.config import ConfigError

MAX_OUTPUT_TOKENS = 2048
TIMEOUT_MS = 30_000
MAX_ATTEMPTS = 3
BACKOFF_SECONDS = (1.0, 2.0)  
MAX_JITTER_SECONDS = 0.5


class LLMError(Exception):
    """Falha do LLM que não adianta repetir (ex.: 400, chave inválida)."""


class LLMUnavailable(LLMError):
    """LLM indisponível depois de esgotar o retry (429, 5xx ou timeout)."""


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]


@dataclass(frozen=True)
class ToolCall:
    name: str
    args: dict[str, Any]
    signature: bytes | None = None


@dataclass(frozen=True)
class ToolResult:

    name: str
    content: str


@dataclass(frozen=True)
class UserMessage:
    text: str


@dataclass(frozen=True)
class LLMResponse:
    text: str
    input_tokens: int
    output_tokens: int
    model: str
    tool_calls: tuple[ToolCall, ...] = ()


Message = UserMessage | LLMResponse | ToolResult


class LLM(Protocol):
    def generate(self, system: str, prompt: str) -> LLMResponse: ...

    def generate_with_tools(
        self, system: str, messages: list[Message], tools: list[ToolSpec]
    ) -> LLMResponse: ...

    def generate_json(self, system: str, prompt: str, schema: dict[str, Any]) -> LLMResponse: ...

    def generate_stream(self, system: str, prompt: str) -> Generator[str, None, LLMResponse]:
        ...


def _is_transient(error: Exception) -> bool:
    if isinstance(error, httpx2.TimeoutException):
        return True
    return isinstance(error, errors.APIError) and (error.code == 429 or 500 <= error.code < 600)


def _output_tokens(usage: types.GenerateContentResponseUsageMetadata | None) -> int:
    if usage is None:
        return 0
    return (usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0)


class GeminiLLM:
    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        client: Any = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not api_key:
            raise ConfigError("GEMINI_API_KEY ausente: defina-a no .env para chamar o Gemini")
        self.model = model
        self._sleep = sleep
        self._client = client or genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=TIMEOUT_MS, retry_options=types.HttpRetryOptions(attempts=1)
            ),
        )

    def generate(self, system: str, prompt: str) -> LLMResponse:
        return self._with_retry(lambda: self._generate_once(system, prompt))

    def generate_with_tools(
        self, system: str, messages: list[Message], tools: list[ToolSpec]
    ) -> LLMResponse:
        """Uma vez do modelo numa conversa com tools. Não executa as tools: só as devolve."""
        return self._with_retry(lambda: self._generate_with_tools_once(system, messages, tools))

    def generate_json(self, system: str, prompt: str, schema: dict[str, Any]) -> LLMResponse:
        return self._with_retry(lambda: self._generate_json_once(system, prompt, schema))

    def generate_stream(self, system: str, prompt: str) -> Generator[str, None, LLMResponse]:
        first, rest = self._with_retry(lambda: self._start_stream(system, prompt))
        texts: list[str] = []
        usage = None
        try:
            for chunk in itertools.chain([first] if first else [], rest):
                usage = chunk.usage_metadata or usage
                if chunk.text:
                    texts.append(chunk.text)
                    yield chunk.text
        except (errors.APIError, httpx2.TimeoutException) as error:
            if _is_transient(error):
                raise LLMUnavailable(f"o Gemini interrompeu o streaming: {error}") from error
            raise LLMError(f"o Gemini interrompeu o streaming: {error}") from error
        return LLMResponse(
            text="".join(texts),
            input_tokens=(usage and usage.prompt_token_count) or 0,
            output_tokens=_output_tokens(usage),
            model=self.model,
        )

    def _with_retry[T](self, call: Callable[[], T]) -> T:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                return call()
            except (errors.APIError, httpx2.TimeoutException) as error:
                if not _is_transient(error):
                    raise LLMError(f"o Gemini recusou a requisição: {error}") from error
                if attempt == MAX_ATTEMPTS:
                    raise LLMUnavailable(
                        f"Gemini indisponível após {MAX_ATTEMPTS} tentativas: {error}"
                    ) from error
                self._sleep(BACKOFF_SECONDS[attempt - 1] + random.uniform(0, MAX_JITTER_SECONDS))
        raise AssertionError("inalcançável")

    def _generate_once(self, system: str, prompt: str) -> LLMResponse:
        response = self._client.models.generate_content(
            model=self.model,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system, max_output_tokens=MAX_OUTPUT_TOKENS
            ),
        )
        usage = response.usage_metadata
        return LLMResponse(
            text=response.text or "",
            input_tokens=(usage and usage.prompt_token_count) or 0,
            output_tokens=_output_tokens(usage),
            model=self.model,
        )

    def _generate_json_once(self, system: str, prompt: str, schema: dict[str, Any]) -> LLMResponse:
        response = self._client.models.generate_content(
            model=self.model,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system,
                max_output_tokens=MAX_OUTPUT_TOKENS,
                response_mime_type="application/json",
                response_json_schema=schema,
            ),
        )
        usage = response.usage_metadata
        return LLMResponse(
            text=response.text or "",
            input_tokens=(usage and usage.prompt_token_count) or 0,
            output_tokens=_output_tokens(usage),
            model=self.model,
        )

    def _start_stream(self, system: str, prompt: str) -> tuple[Any, Iterator[Any]]:
        stream = iter(
            self._client.models.generate_content_stream(
                model=self.model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system, max_output_tokens=MAX_OUTPUT_TOKENS
                ),
            )
        )
        for chunk in stream:
            if chunk.text:
                return chunk, stream
        return None, stream

    def _generate_with_tools_once(
        self, system: str, messages: list[Message], tools: list[ToolSpec]
    ) -> LLMResponse:
        response = self._client.models.generate_content(
            model=self.model,
            contents=_to_contents(messages),
            config=types.GenerateContentConfig(
                system_instruction=system,
                max_output_tokens=MAX_OUTPUT_TOKENS,
                tools=[
                    types.Tool(
                        function_declarations=[
                            types.FunctionDeclaration(
                                name=tool.name,
                                description=tool.description,
                                parameters_json_schema=tool.parameters,
                            )
                            for tool in tools
                        ]
                    )
                ],
                automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
                tool_config=types.ToolConfig(
                    function_calling_config=types.FunctionCallingConfig(
                        mode=types.FunctionCallingConfigMode.AUTO
                    )
                ),
            ),
        )
        content = response.candidates[0].content if response.candidates else None
        parts = (content and content.parts) or []
        usage = response.usage_metadata
        return LLMResponse(
            text="".join(part.text for part in parts if part.text and not part.thought),
            input_tokens=(usage and usage.prompt_token_count) or 0,
            output_tokens=_output_tokens(usage),
            model=self.model,
            tool_calls=tuple(
                ToolCall(
                    name=part.function_call.name or "",
                    args=dict(part.function_call.args or {}),
                    signature=part.thought_signature,
                )
                for part in parts
                if part.function_call
            ),
        )


def _to_contents(messages: list[Message]) -> list[types.Content]:
    contents: list[types.Content] = []
    for message in messages:
        if isinstance(message, UserMessage):
            contents.append(types.Content(role="user", parts=[types.Part(text=message.text)]))
        elif isinstance(message, LLMResponse):
            parts = [types.Part(text=message.text)] if message.text else []
            parts += [
                types.Part(
                    function_call=types.FunctionCall(name=call.name, args=call.args),
                    thought_signature=call.signature,
                )
                for call in message.tool_calls
            ]
            contents.append(types.Content(role="model", parts=parts))
        else:
            part = types.Part.from_function_response(
                name=message.name, response={"result": message.content}
            )
            previous = contents[-1] if contents else None
            if previous and previous.parts and previous.parts[0].function_response:
                previous.parts.append(part)
            else:
                contents.append(types.Content(role="user", parts=[part]))
    return contents
