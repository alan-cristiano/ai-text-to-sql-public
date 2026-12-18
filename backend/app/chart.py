import json
import logging
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Literal, get_args

from app.llm import LLM, LLMError, LLMResponse
from app.prompts import LOCAL_PROMPTS, Prompt, build_chart_prompt
from app.sql_guard import QueryResult

log = logging.getLogger(__name__)

ChartType = Literal["bar", "line", "pie", "none"]
CHART_TYPES: tuple[ChartType, ...] = get_args(ChartType)

SAMPLE_ROWS = 5  

CHART_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "chart_type": {"type": "string", "enum": list(CHART_TYPES)},
        "x": {"type": "string", "description": "Coluna do eixo x (categoria ou tempo)"},
        "y": {"type": "string", "description": "Coluna numérica do eixo y"},
    },
    "required": ["chart_type", "x", "y"],
}


@dataclass(frozen=True)
class ChartSpec:
    chart_type: ChartType
    x: str | None
    y: str | None


NO_CHART = ChartSpec("none", None, None)


def choose_chart(
    question: str, result: QueryResult, llm: LLM, *, prompt: Prompt = LOCAL_PROMPTS.chart
) -> tuple[ChartSpec, LLMResponse | None]:
    if not result.rows:
        return NO_CHART, None
    data = {"columns": result.columns, "rows": [list(r) for r in result.rows[:SAMPLE_ROWS]]}
    user_prompt = build_chart_prompt(question, json.dumps(data, ensure_ascii=False, default=str))
    try:
        response = llm.generate_json(prompt.compile(), user_prompt, CHART_SCHEMA)
    except LLMError as error:  # inclui LLMUnavailable: sem gráfico, mas a resposta segue
        log.info("gráfico: falha do LLM, sem gráfico: %s", error)
        return NO_CHART, None
    chart = _validate(response.text, result)
    log.info("gráfico: LLM=%r -> %s", response.text, chart)
    return chart, response


def _validate(text: str, result: QueryResult) -> ChartSpec:
    try:
        spec = json.loads(text)
    except json.JSONDecodeError:
        return NO_CHART
    if not isinstance(spec, dict):
        return NO_CHART
    chart_type, x, y = spec.get("chart_type"), spec.get("x"), spec.get("y")
    if chart_type not in CHART_TYPES or chart_type == "none":
        return NO_CHART
    if not isinstance(x, str) or not isinstance(y, str):
        return NO_CHART
    if x not in result.columns or y not in result.columns:
        return NO_CHART
    if not _is_numeric_column(result, result.columns.index(y)):
        return NO_CHART
    return ChartSpec(chart_type, x, y)


def _is_numeric_column(result: QueryResult, index: int) -> bool:
    values = [row[index] for row in result.rows if row[index] is not None]
    return bool(values) and all(
        isinstance(v, int | float | Decimal) and not isinstance(v, bool) for v in values
    )
