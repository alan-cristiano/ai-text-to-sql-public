from collections.abc import Generator, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import psycopg

from app.llm import LLM, LLMResponse, Message, ToolSpec

TOKENS_PER_PRICE_UNIT = 1_000_000
SESSION_COST_LIMIT = Decimal("0.50")


@dataclass(frozen=True)
class ModelPrice:

    input: Decimal
    output: Decimal


PRICES: dict[str, ModelPrice] = {
    "gemini-3.5-flash-lite": ModelPrice(input=Decimal("0.30"), output=Decimal("2.50")),
}


class UnknownModelPriceError(Exception):
    """Modelo sem preço cadastrado: sem preço não há como impor o limite de custo."""


def calculate_cost(model: str, input_tokens: int, output_tokens: int) -> Decimal:
    price = PRICES.get(model)
    if price is None:
        raise UnknownModelPriceError(
            f"modelo '{model}' sem preço cadastrado; adicione-o em PRICES (app/costs.py)"
        )
    return (input_tokens * price.input + output_tokens * price.output) / TOKENS_PER_PRICE_UNIT


def record_usage(conn: psycopg.Connection, session_id: UUID, response: LLMResponse) -> Decimal:
    cost = calculate_cost(response.model, response.input_tokens, response.output_tokens)
    conn.execute(
        "INSERT INTO usage_logs (session_id, model, input_tokens, output_tokens, cost)"
        " VALUES (%s, %s, %s, %s, %s)",
        (session_id, response.model, response.input_tokens, response.output_tokens, cost),
    )
    return cost


def session_total(conn: psycopg.Connection, session_id: UUID) -> Decimal:
    row = conn.execute(
        "SELECT coalesce(sum(cost), 0) FROM usage_logs WHERE session_id = %s", (session_id,)
    ).fetchone()
    assert row is not None  
    return Decimal(row[0])


@dataclass(frozen=True)
class UsageCall:

    model: str
    input_tokens: int
    output_tokens: int
    cost: Decimal
    created_at: datetime


def session_calls(conn: psycopg.Connection, session_id: UUID) -> list[UsageCall]:
    rows = conn.execute(
        "SELECT model, input_tokens, output_tokens, cost, created_at FROM usage_logs"
        " WHERE session_id = %s ORDER BY created_at, id",
        (session_id,),
    ).fetchall()
    return [UsageCall(*row) for row in rows]


@dataclass(frozen=True)
class Usage:

    input_tokens: int
    output_tokens: int
    cost: Decimal


def total_usage(responses: Iterable[LLMResponse]) -> Usage:
    responses = list(responses)
    return Usage(
        input_tokens=sum(r.input_tokens for r in responses),
        output_tokens=sum(r.output_tokens for r in responses),
        cost=sum(
            (calculate_cost(r.model, r.input_tokens, r.output_tokens) for r in responses),
            Decimal(0),
        ),
    )


@dataclass
class MeteredLLM:

    llm: LLM
    responses: list[LLMResponse] = field(default_factory=list)

    def generate(self, system: str, prompt: str) -> LLMResponse:
        return self._keep(self.llm.generate(system, prompt))

    def generate_with_tools(
        self, system: str, messages: list[Message], tools: list[ToolSpec]
    ) -> LLMResponse:
        return self._keep(self.llm.generate_with_tools(system, messages, tools))

    def generate_json(self, system: str, prompt: str, schema: dict[str, Any]) -> LLMResponse:
        return self._keep(self.llm.generate_json(system, prompt, schema))

    def generate_stream(self, system: str, prompt: str) -> Generator[str, None, LLMResponse]:
        response = yield from self.llm.generate_stream(system, prompt)
        return self._keep(response)

    def _keep(self, response: LLMResponse) -> LLMResponse:
        self.responses.append(response)
        return response
