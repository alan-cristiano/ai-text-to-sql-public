from collections.abc import Generator
from decimal import Decimal
from typing import Any, cast

import pytest

from app.config import DEFAULT_GEMINI_MODEL
from app.costs import (
    PRICES,
    MeteredLLM,
    UnknownModelPriceError,
    Usage,
    calculate_cost,
    total_usage,
)
from app.llm import LLMError, LLMResponse, UserMessage
from tests.fakes import FakeLLM

MODEL = "gemini-3.5-flash-lite"  


def test_one_million_input_tokens_cost_the_input_price() -> None:
    assert calculate_cost(MODEL, input_tokens=1_000_000, output_tokens=0) == Decimal("0.30")


def test_one_million_output_tokens_cost_the_output_price() -> None:
    assert calculate_cost(MODEL, input_tokens=0, output_tokens=1_000_000) == Decimal("2.50")


def test_sums_input_and_output_costs() -> None:
    cost = calculate_cost(MODEL, input_tokens=1_200, output_tokens=350)

    assert cost == Decimal("0.001235")


def test_a_single_input_token_keeps_its_exact_cost() -> None:
    assert calculate_cost(MODEL, input_tokens=1, output_tokens=0) == Decimal("0.0000003")


def test_zero_tokens_cost_nothing() -> None:
    assert calculate_cost(MODEL, input_tokens=0, output_tokens=0) == 0


def test_default_model_has_a_price() -> None:
    assert DEFAULT_GEMINI_MODEL in PRICES


def test_model_without_price_raises_clear_error() -> None:
    with pytest.raises(UnknownModelPriceError, match=r"modelo-desconhecido.*costs\.py"):
        calculate_cost("modelo-desconhecido", input_tokens=10, output_tokens=5)


def _response(input_tokens: int, output_tokens: int) -> LLMResponse:
    return LLMResponse("ok", input_tokens, output_tokens, MODEL)


def test_metered_llm_keeps_every_response_in_call_order() -> None:
    inner = FakeLLM(
        [_response(10, 1), _response(20, 2)],
        json_script=['{"chart_type": "none"}'],
        stream_usage=(40, 4),
        model=MODEL,
    )
    llm = MeteredLLM(inner)

    first = llm.generate("sistema", "?")
    llm.generate_with_tools("sistema", [UserMessage("?")], [])
    llm.generate_json("sistema", "dados", {"type": "object"})
    tokens = list(llm.generate_stream("sistema", "explique"))

    assert first == _response(10, 1)  
    assert tokens == ["Explicação ", "do resultado."]  
    assert [(r.input_tokens, r.output_tokens) for r in llm.responses] == [
        (10, 1),
        (20, 2),
        (0, 0),
        (40, 4),
    ]


def test_metered_llm_returns_the_stream_response() -> None:
    llm = MeteredLLM(FakeLLM([], stream_usage=(40, 4), model=MODEL))

    response = yield_from_and_return(llm.generate_stream("sistema", "explique"))

    assert response == LLMResponse("Explicação do resultado.", 40, 4, MODEL)


def test_metered_llm_does_not_record_failed_calls() -> None:
    llm = MeteredLLM(FakeLLM([LLMError("falhou")], stream_script=[["Meio ", LLMError("caiu")]]))

    with pytest.raises(LLMError):
        llm.generate("sistema", "?")
    with pytest.raises(LLMError):
        list(llm.generate_stream("sistema", "explique"))

    assert llm.responses == []


def test_total_usage_sums_tokens_and_costs() -> None:
    usage = total_usage([_response(1_000_000, 0), _response(1_200, 350)])

    assert usage == Usage(input_tokens=1_001_200, output_tokens=350, cost=Decimal("0.301235"))


def test_total_usage_of_no_calls_is_zero() -> None:
    assert total_usage([]) == Usage(input_tokens=0, output_tokens=0, cost=Decimal("0"))


def yield_from_and_return[T](generator: Generator[Any, None, T]) -> T:
    while True:
        try:
            next(generator)
        except StopIteration as stop:
            return cast(T, stop.value)
