import ast
from collections.abc import Generator, Iterator
from pathlib import Path
from typing import Any

import httpx2
import pytest
from google.genai import errors, types

from app.config import ConfigError
from app.llm import (
    LLM,
    MAX_ATTEMPTS,
    GeminiLLM,
    LLMError,
    LLMResponse,
    LLMUnavailable,
    Message,
    ToolCall,
    ToolResult,
    ToolSpec,
    UserMessage,
)
from tests.fakes import FakeLLM

APP_DIR = Path(__file__).resolve().parents[2] / "app"


def _response(
    text: str, input_tokens: int = 12, output_tokens: int = 7, thoughts_tokens: int | None = None
) -> Any:
    return types.GenerateContentResponse(
        candidates=[
            types.Candidate(content=types.Content(role="model", parts=[types.Part(text=text)]))
        ],
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=input_tokens,
            candidates_token_count=output_tokens,
            thoughts_token_count=thoughts_tokens,
        ),
    )


def _api_error(code: int) -> errors.APIError:
    body = {"error": {"code": code, "message": f"erro {code}", "status": "X"}}
    if code >= 500:
        return errors.ServerError(code, body)
    return errors.ClientError(code, body)


class FakeModels:

    def __init__(self, script: list[Any]) -> None:
        self.script = script
        self.calls: list[dict[str, Any]] = []

    def generate_content(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def generate_content_stream(self, **kwargs: Any) -> Iterator[Any]:
        self.calls.append(kwargs)
        for chunk in self.script.pop(0):
            if isinstance(chunk, Exception):
                raise chunk
            yield chunk


class FakeClient:
    def __init__(self, script: list[Any]) -> None:
        self.models = FakeModels(script)


def _llm(script: list[Any]) -> tuple[GeminiLLM, FakeClient, list[float]]:
    client = FakeClient(script)
    waits: list[float] = []
    llm = GeminiLLM(api_key="fake", model="modelo-x", client=client, sleep=waits.append)
    return llm, client, waits


def test_returns_text_and_token_usage() -> None:
    llm, _, waits = _llm([_response("SELECT 1", input_tokens=12, output_tokens=7)])

    result = llm.generate("sistema", "pergunta")

    expected = LLMResponse(text="SELECT 1", input_tokens=12, output_tokens=7, model="modelo-x")
    assert result == expected
    assert waits == []


def test_output_tokens_include_thinking_tokens() -> None:
    llm, _, _ = _llm([_response("SELECT 1", output_tokens=7, thoughts_tokens=30)])

    assert llm.generate("sistema", "pergunta").output_tokens == 37


def test_json_output_tokens_include_thinking_tokens() -> None:
    llm, _, _ = _llm([_response("{}", output_tokens=7, thoughts_tokens=30)])

    assert llm.generate_json("sistema", "pergunta", {"type": "object"}).output_tokens == 37


def test_sends_system_prompt_model_and_max_output_tokens() -> None:
    llm, client, _ = _llm([_response("ok")])

    llm.generate("sistema", "pergunta")

    call = client.models.calls[0]
    assert call["model"] == "modelo-x"
    assert call["contents"] == "pergunta"
    assert call["config"].system_instruction == "sistema"
    assert call["config"].max_output_tokens == 2048


@pytest.mark.parametrize(
    "transient",
    [_api_error(429), _api_error(500), _api_error(503), httpx2.TimeoutException("timeout")],
    ids=["429", "500", "503", "timeout"],
)
def test_retries_transient_error_then_succeeds(transient: Exception) -> None:
    llm, client, waits = _llm([transient, _response("SELECT 1")])

    result = llm.generate("sistema", "pergunta")

    assert result.text == "SELECT 1"
    assert len(client.models.calls) == 2
    assert len(waits) == 1


def test_gives_up_after_three_attempts_with_llm_unavailable() -> None:
    llm, client, _ = _llm([_api_error(503), _api_error(429), _api_error(500)])

    with pytest.raises(LLMUnavailable):
        llm.generate("sistema", "pergunta")

    assert MAX_ATTEMPTS == 3
    assert len(client.models.calls) == 3


def test_waits_grow_exponentially_with_jitter() -> None:
    llm, _, waits = _llm([_api_error(503), _api_error(503), _api_error(503)])

    with pytest.raises(LLMUnavailable):
        llm.generate("sistema", "pergunta")

    assert len(waits) == 2
    assert 1.0 <= waits[0] < 1.5
    assert 2.0 <= waits[1] < 2.5


@pytest.mark.parametrize("code", [400, 401, 403, 404])
def test_does_not_retry_non_transient_client_error(code: int) -> None:
    llm, client, waits = _llm([_api_error(code)])

    with pytest.raises(LLMError) as error:
        llm.generate("sistema", "pergunta")

    assert not isinstance(error.value, LLMUnavailable)
    assert len(client.models.calls) == 1
    assert waits == []


def test_requires_api_key() -> None:
    with pytest.raises(ConfigError, match="GEMINI_API_KEY"):
        GeminiLLM(api_key="", model="modelo-x")


def test_only_llm_module_imports_google_genai() -> None:
    offenders = []
    for path in APP_DIR.rglob("*.py"):
        if path.name == "llm.py":
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules = [node.module, *(f"{node.module}.{a.name}" for a in node.names)]
            if any(m == "google.genai" or m.startswith("google.genai.") for m in modules):
                offenders.append(path.name)

    assert offenders == []


RUN_QUERY = ToolSpec(
    name="run_query",
    description="Executa um SELECT",
    parameters={"type": "object", "properties": {"sql": {"type": "string"}}, "required": ["sql"]},
)


def _content_response(parts: list[types.Part]) -> Any:
    return types.GenerateContentResponse(
        candidates=[types.Candidate(content=types.Content(role="model", parts=parts))],
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=20, candidates_token_count=5
        ),
    )


def test_tools_response_exposes_function_calls_as_neutral_tool_calls() -> None:
    function_call = types.FunctionCall(name="run_query", args={"sql": "SELECT 1"})
    part = types.Part(function_call=function_call, thought_signature=b"assinatura")
    llm, _, _ = _llm([_content_response([part])])

    result = llm.generate_with_tools("sistema", [UserMessage("pergunta")], [RUN_QUERY])

    assert result.text == ""
    assert result.tool_calls == (
        ToolCall(name="run_query", args={"sql": "SELECT 1"}, signature=b"assinatura"),
    )
    assert (result.input_tokens, result.output_tokens) == (20, 5)


def test_tools_response_with_only_text_has_no_tool_calls() -> None:
    llm, _, _ = _llm([_content_response([types.Part(text="Pronto.")])])

    result = llm.generate_with_tools("sistema", [UserMessage("pergunta")], [RUN_QUERY])

    assert result.text == "Pronto."
    assert result.tool_calls == ()


def test_tools_request_declares_tool_and_disables_automatic_calling() -> None:
    llm, client, _ = _llm([_content_response([types.Part(text="ok")])])

    llm.generate_with_tools("sistema", [UserMessage("pergunta")], [RUN_QUERY])

    config = client.models.calls[0]["config"]
    declaration = config.tools[0].function_declarations[0]
    assert declaration.name == "run_query"
    assert declaration.parameters_json_schema == RUN_QUERY.parameters
    assert config.automatic_function_calling.disable is True
    assert config.tool_config.function_calling_config.mode == types.FunctionCallingConfigMode.AUTO
    assert config.system_instruction == "sistema"
    assert config.max_output_tokens == 2048


def test_tools_request_converts_history_to_gemini_contents() -> None:
    llm, client, _ = _llm([_content_response([types.Part(text="ok")])])
    call = ToolCall(name="run_query", args={"sql": "SELECT 1"}, signature=b"assinatura")
    history: list[Message] = [
        UserMessage("pergunta"),
        LLMResponse(text="", input_tokens=1, output_tokens=1, model="m", tool_calls=(call,)),
        ToolResult(name="run_query", content="resultado"),
    ]

    llm.generate_with_tools("sistema", history, [RUN_QUERY])

    user, model, tool = client.models.calls[0]["contents"]
    assert (user.role, user.parts[0].text) == ("user", "pergunta")
    assert model.role == "model"
    assert model.parts[0].function_call.name == "run_query"
    assert model.parts[0].function_call.args == {"sql": "SELECT 1"}
    assert model.parts[0].thought_signature == b"assinatura"
    assert tool.role == "user"
    assert tool.parts[0].function_response.name == "run_query"
    assert tool.parts[0].function_response.response == {"result": "resultado"}


def test_consecutive_tool_results_go_in_a_single_content() -> None:
    llm, client, _ = _llm([_content_response([types.Part(text="ok")])])
    history: list[Message] = [
        UserMessage("pergunta"),
        ToolResult(name="run_query", content="a"),
        ToolResult(name="run_query", content="b"),
    ]

    llm.generate_with_tools("sistema", history, [RUN_QUERY])

    contents = client.models.calls[0]["contents"]
    assert len(contents) == 2
    assert len(contents[1].parts) == 2


def test_tools_request_retries_transient_error() -> None:
    llm, client, waits = _llm([_api_error(503), _content_response([types.Part(text="ok")])])

    result = llm.generate_with_tools("sistema", [UserMessage("pergunta")], [RUN_QUERY])

    assert result.text == "ok"
    assert len(client.models.calls) == 2
    assert len(waits) == 1


def test_fake_llm_scripts_tool_calls_and_records_history() -> None:
    call = ToolCall(name="run_query", args={"sql": "SELECT 1"})
    fake: LLM = FakeLLM([call, "Pronto."])
    history: list[Message] = [UserMessage("pergunta")]

    first = fake.generate_with_tools("sistema", history, [RUN_QUERY])
    history.append(first)
    second = fake.generate_with_tools("sistema", history, [RUN_QUERY])

    assert first.tool_calls == (call,)
    assert (second.text, second.tool_calls) == ("Pronto.", ())
    assert isinstance(fake, FakeLLM)
    assert [len(c.messages) for c in fake.calls] == [1, 2]


def test_fake_llm_follows_script_and_records_calls() -> None:
    fake: LLM = FakeLLM(["SELECT 1", LLMUnavailable("fora do ar")])

    assert fake.generate("sistema", "pergunta").text == "SELECT 1"
    with pytest.raises(LLMUnavailable):
        fake.generate("sistema", "de novo")
    assert isinstance(fake, FakeLLM)
    assert [call.prompt for call in fake.calls] == ["pergunta", "de novo"]


JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"chart_type": {"type": "string", "enum": ["bar", "none"]}},
    "required": ["chart_type"],
}


def test_json_request_sends_schema_and_returns_raw_text() -> None:
    llm, client, _ = _llm([_response('{"chart_type": "bar"}', input_tokens=9, output_tokens=4)])

    result = llm.generate_json("sistema", "pergunta", JSON_SCHEMA)

    assert result == LLMResponse(
        text='{"chart_type": "bar"}', input_tokens=9, output_tokens=4, model="modelo-x"
    )
    call = client.models.calls[0]
    assert call["contents"] == "pergunta"
    config = call["config"]
    assert config.response_mime_type == "application/json"
    assert config.response_json_schema == JSON_SCHEMA
    assert config.system_instruction == "sistema"
    assert config.max_output_tokens == 2048


def test_json_request_retries_transient_error() -> None:
    llm, client, waits = _llm([_api_error(429), _response("{}")])

    result = llm.generate_json("sistema", "pergunta", JSON_SCHEMA)

    assert result.text == "{}"
    assert len(client.models.calls) == 2
    assert len(waits) == 1


def test_fake_llm_scripts_json_separately_and_defaults_to_no_chart() -> None:
    fake: LLM = FakeLLM(["texto"], json_script=['{"chart_type": "bar"}', LLMError("falhou")])

    assert fake.generate_json("sistema", "p1", JSON_SCHEMA).text == '{"chart_type": "bar"}'
    with pytest.raises(LLMError):
        fake.generate_json("sistema", "p2", JSON_SCHEMA)
    default = fake.generate_json("sistema", "p3", JSON_SCHEMA)
    assert isinstance(fake, FakeLLM)
    assert '"none"' in default.text
    assert [call.prompt for call in fake.json_calls] == ["p1", "p2", "p3"]
    assert fake.calls == []  


def test_stream_yields_text_chunks_in_order_skipping_empty_ones() -> None:
    llm, client, waits = _llm([[_response("Os 5 "), _response(""), _response("produtos.")]])

    chunks = list(llm.generate_stream("sistema", "pergunta"))

    assert chunks == ["Os 5 ", "produtos."]
    assert waits == []
    call = client.models.calls[0]
    assert call["model"] == "modelo-x"
    assert call["contents"] == "pergunta"
    assert call["config"].system_instruction == "sistema"
    assert call["config"].max_output_tokens == 2048


def _drain(stream: Generator[str, None, LLMResponse]) -> tuple[list[str], LLMResponse]:
    chunks: list[str] = []
    while True:
        try:
            chunks.append(next(stream))
        except StopIteration as stop:
            return chunks, stop.value


def test_stream_returns_full_text_and_token_usage_of_the_last_chunk() -> None:
    llm, _, _ = _llm(
        [
            [
                _response("Os 5 ", input_tokens=40, output_tokens=2),
                _response("produtos.", input_tokens=40, output_tokens=9),
            ]
        ]
    )

    chunks, response = _drain(llm.generate_stream("sistema", "pergunta"))

    assert chunks == ["Os 5 ", "produtos."]
    assert response == LLMResponse(
        text="Os 5 produtos.", input_tokens=40, output_tokens=9, model="modelo-x"
    )


def test_stream_output_tokens_include_thinking_tokens() -> None:
    llm, _, _ = _llm([[_response("ok", output_tokens=9, thoughts_tokens=30)]])

    _, response = _drain(llm.generate_stream("sistema", "pergunta"))

    assert response.output_tokens == 39


def test_tools_output_tokens_include_thinking_tokens() -> None:
    llm, _, _ = _llm([_response("SELECT 1", output_tokens=5, thoughts_tokens=30)])

    result = llm.generate_with_tools("sistema", [UserMessage("pergunta")], [RUN_QUERY])

    assert result.output_tokens == 35


def test_stream_retries_transient_error_before_first_chunk() -> None:
    llm, client, waits = _llm([[_api_error(503)], [_response("ok")]])

    chunks = list(llm.generate_stream("sistema", "pergunta"))

    assert chunks == ["ok"]
    assert len(client.models.calls) == 2
    assert len(waits) == 1


def test_stream_does_not_retry_after_first_chunk() -> None:
    llm, client, waits = _llm([[_response("Os 5 "), _api_error(503)]])
    received: list[str] = []

    with pytest.raises(LLMUnavailable):
        for chunk in llm.generate_stream("sistema", "pergunta"):
            received.append(chunk)

    assert received == ["Os 5 "]
    assert len(client.models.calls) == 1
    assert waits == []


def test_stream_does_not_retry_non_transient_error() -> None:
    llm, client, _ = _llm([[_api_error(400)]])

    with pytest.raises(LLMError) as error:
        list(llm.generate_stream("sistema", "pergunta"))

    assert not isinstance(error.value, LLMUnavailable)
    assert len(client.models.calls) == 1


def test_fake_llm_scripts_stream_tokens_and_errors_with_default() -> None:
    fake: LLM = FakeLLM([], stream_script=[["Os ", "5."], ["Os ", LLMUnavailable("caiu")]])

    assert list(fake.generate_stream("sistema", "p1")) == ["Os ", "5."]
    received: list[str] = []
    with pytest.raises(LLMUnavailable):
        for token in fake.generate_stream("sistema", "p2"):
            received.append(token)
    default = list(fake.generate_stream("sistema", "p3"))
    assert isinstance(fake, FakeLLM)
    assert received == ["Os "]
    assert default  
    assert [call.prompt for call in fake.stream_calls] == ["p1", "p2", "p3"]
    assert fake.calls == []


def test_fake_llm_stream_returns_text_and_scripted_usage() -> None:
    fake = FakeLLM([], stream_script=[["Os ", "5."]], stream_usage=(30, 4))

    chunks, response = _drain(fake.generate_stream("sistema", "p"))

    assert chunks == ["Os ", "5."]
    assert response == LLMResponse(
        text="Os 5.", input_tokens=30, output_tokens=4, model="fake-model"
    )
