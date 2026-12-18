import json
from datetime import date
from decimal import Decimal

import pytest

from app.chart import CHART_SCHEMA, NO_CHART, SAMPLE_ROWS, ChartSpec, ChartType, choose_chart
from app.llm import LLMError, LLMUnavailable
from app.prompts import CHART_PROMPT, Prompt
from app.sql_guard import QueryResult
from tests.fakes import FakeLLM

TOP_PRODUCTS = QueryResult(
    columns=["product", "total_vendas"],
    rows=[("Notebook", Decimal("1500.50")), ("Mouse", 320), ("Teclado", 210.0)],
    truncated=False,
)


def _spec(chart_type: str, x: str, y: str) -> str:
    return json.dumps({"chart_type": chart_type, "x": x, "y": y})


def _choose(json_reply: str | Exception, result: QueryResult = TOP_PRODUCTS) -> ChartSpec:
    llm = FakeLLM([], json_script=[json_reply])
    chart, _ = choose_chart("Top produtos?", result, llm)
    return chart


@pytest.mark.parametrize("chart_type", ["bar", "line", "pie"])
def test_valid_spec_passes(chart_type: ChartType) -> None:
    chart = _choose(_spec(chart_type, "product", "total_vendas"))

    assert chart == ChartSpec(chart_type, "product", "total_vendas")


def test_none_from_llm_returns_no_chart_without_axes() -> None:
    assert _choose(_spec("none", "product", "total_vendas")) == NO_CHART
    assert (NO_CHART.chart_type, NO_CHART.x, NO_CHART.y) == ("none", None, None)


@pytest.mark.parametrize(
    ("x", "y"),
    [("produto", "total_vendas"), ("product", "total")],
    ids=["x-inexistente", "y-inexistente"],
)
def test_missing_column_returns_none(x: str, y: str) -> None:
    assert _choose(_spec("bar", x, y)) == NO_CHART


def test_non_numeric_y_returns_none() -> None:
    assert _choose(_spec("bar", "total_vendas", "product")) == NO_CHART


def test_y_with_dates_returns_none() -> None:
    result = QueryResult(columns=["mes", "dia"], rows=[(1, date(2025, 1, 1))], truncated=False)

    assert _choose(_spec("line", "mes", "dia"), result) == NO_CHART


def test_y_with_booleans_returns_none() -> None:
    result = QueryResult(columns=["state", "ativo"], rows=[("SP", True)], truncated=False)

    assert _choose(_spec("bar", "state", "ativo"), result) == NO_CHART


def test_y_ignores_nulls_but_needs_one_number() -> None:
    some_null = QueryResult(columns=["m", "v"], rows=[("jan", None), ("fev", 3)], truncated=False)
    all_null = QueryResult(columns=["m", "v"], rows=[("jan", None)], truncated=False)

    assert _choose(_spec("line", "m", "v"), some_null) == ChartSpec("line", "m", "v")
    assert _choose(_spec("line", "m", "v"), all_null) == NO_CHART


@pytest.mark.parametrize(
    "reply",
    [
        "não é json",
        "[1, 2]",
        '{"chart_type": "bar"}',
        '{"chart_type": "scatter", "x": "product", "y": "total_vendas"}',
        '{"chart_type": "bar", "x": 1, "y": "total_vendas"}',
    ],
    ids=["texto", "lista", "sem-eixos", "tipo-desconhecido", "x-nao-texto"],
)
def test_invalid_or_malformed_json_returns_none(reply: str) -> None:
    assert _choose(reply) == NO_CHART


def test_empty_result_returns_none_without_calling_llm() -> None:
    llm = FakeLLM([])
    empty = QueryResult(columns=["product", "total_vendas"], rows=[], truncated=False)

    chart, response = choose_chart("Top produtos?", empty, llm)

    assert chart == NO_CHART
    assert response is None
    assert llm.json_calls == []


@pytest.mark.parametrize(
    "error", [LLMUnavailable("fora do ar"), LLMError("400")], ids=["indisponivel", "recusado"]
)
def test_llm_failure_degrades_to_none(error: Exception) -> None:
    assert _choose(error) == NO_CHART


def test_returns_llm_response_for_token_accounting() -> None:
    llm = FakeLLM([], json_script=[_spec("bar", "product", "total_vendas")])

    _, response = choose_chart("Top produtos?", TOP_PRODUCTS, llm)

    assert response is not None
    assert response.model == "fake-model"


def test_prompt_has_question_columns_and_limited_sample_as_untrusted_data() -> None:
    many = QueryResult(
        columns=["n", "v"], rows=[(f"linha{i}", i) for i in range(20)], truncated=False
    )
    llm = FakeLLM([], json_script=[_spec("bar", "n", "v")])

    choose_chart("Vendas por linha?", many, llm)

    prompt = llm.json_calls[0].prompt
    assert "Vendas por linha?" in prompt
    assert "<dados_nao_confiaveis>" in prompt
    assert f"linha{SAMPLE_ROWS - 1}" in prompt
    assert f"linha{SAMPLE_ROWS}" not in prompt


def test_schema_constrains_chart_type_and_requires_axes() -> None:
    assert CHART_SCHEMA["properties"]["chart_type"]["enum"] == ["bar", "line", "pie", "none"]
    assert set(CHART_SCHEMA["required"]) == {"chart_type", "x", "y"}


def test_uses_given_system_prompt() -> None:
    llm = FakeLLM([])
    prompt = Prompt(CHART_PROMPT, "Gráfico v2.", version=2)

    choose_chart("Top produtos?", TOP_PRODUCTS, llm, prompt=prompt)

    assert llm.json_calls[0].system == "Gráfico v2."
