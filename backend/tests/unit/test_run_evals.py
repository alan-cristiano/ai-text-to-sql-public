from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any, NoReturn

import pytest

from app.llm import LLMUnavailable, ToolCall
from app.sql_guard import QueryResult
from evals.dataset import EvalCase
from evals.run_evals import (
    Attempt,
    EvalAborted,
    EvalRunner,
    Throttle,
    choose_run_name,
    format_report,
    hit_rate,
    json_rows,
    total_rate,
)
from tests.fakes import FakeLLM, RecordingTracer

CASE = EvalCase(id="clientes_por_estado", question="Clientes por estado?", sql="SELECT 1")
EXPECTED = [("SP", 48), ("RJ", 30)]
SCHEMA = "customers: clientes"


class UnusedConnection:
    def __getattr__(self, name: str) -> NoReturn:
        raise AssertionError(f"o banco não deveria ser usado (acessou {name!r})")


@dataclass
class FakeExecutor:

    script: list[QueryResult]
    executed: list[str] = field(default_factory=list)

    def __call__(self, conn: Any, sql: str) -> QueryResult:
        self.executed.append(sql)
        return self.script.pop(0)


def rows(*values: tuple[Any, ...]) -> QueryResult:
    return QueryResult(columns=["state", "total"], rows=list(values), truncated=False)


def answer(sql: str) -> list[str | ToolCall | Exception]:
    return [ToolCall(name="run_query", args={"sql": sql}), "pronto"]


def make_runner(
    llm: FakeLLM, executor: FakeExecutor, tracer: RecordingTracer | None = None
) -> EvalRunner:
    conn: Any = UnusedConnection()
    return EvalRunner(
        cases={CASE.id: CASE},
        expected={CASE.id: EXPECTED},
        llm=llm,
        conn=conn,
        schema=SCHEMA,
        tracer=tracer or RecordingTracer(),
        run_name="run-teste",
        wait=lambda: None,
        execute=executor,
    )


def test_counts_hits_over_three_attempts() -> None:
    sql = "SELECT state, count(*) FROM customers GROUP BY state"
    llm = FakeLLM(script=[*answer(sql), *answer(sql), *answer(sql)])
    executor = FakeExecutor(
        [rows(("RJ", 30), ("SP", 48)), rows(("SP", 48)), rows(("SP", 48), ("RJ", 30))]
    )

    output = make_runner(llm, executor).run(CASE.id)

    assert output["acertos"] == 2
    assert output["tentativas"] == 3
    assert output["sqls"] == executor.executed  


def test_agent_error_counts_as_a_miss_and_keeps_going() -> None:
    sql = "SELECT state, count(*) FROM customers GROUP BY state"
    no_tool = ["não sei", "não sei", "não sei"] 
    llm = FakeLLM(script=[*no_tool, *answer(sql), *answer(sql)])
    executor = FakeExecutor([rows(*EXPECTED), rows(*EXPECTED)])

    output = make_runner(llm, executor).run(CASE.id)

    assert output["acertos"] == 2
    assert output["sqls"][0] is None
    assert output["erros"][0] is not None


def test_each_attempt_is_a_span_inside_the_case_trace() -> None:
    sql = "SELECT 1"
    llm = FakeLLM(script=[*answer(sql), *answer(sql), *answer(sql)])
    executor = FakeExecutor([rows(*EXPECTED), rows(*EXPECTED), rows(*EXPECTED)])
    tracer = RecordingTracer()

    make_runner(llm, executor, tracer).run(CASE.id)

    [trace] = tracer.traces
    assert trace.session_id == "run-teste"
    assert trace.input == {"question": CASE.question}
    assert [child.name for child in trace.children] == ["tentativa-1", "tentativa-2", "tentativa-3"]
    first = trace.children[0]
    assert [child.kind for child in first.children] == ["generation", "span", "generation"]
    assert trace.ended and first.ended


def test_waits_before_every_attempt() -> None:
    sql = "SELECT 1"
    llm = FakeLLM(script=[*answer(sql), *answer(sql), *answer(sql)])
    executor = FakeExecutor([rows(*EXPECTED), rows(*EXPECTED), rows(*EXPECTED)])
    waits: list[None] = []
    runner = make_runner(llm, executor)
    runner.wait = lambda: waits.append(None)

    runner.run(CASE.id)

    assert len(waits) == 3


def test_llm_unavailable_aborts_this_and_the_next_cases_without_calling_the_llm() -> None:
    llm = FakeLLM(script=[LLMUnavailable("cota esgotada")])
    tracer = RecordingTracer()
    runner = make_runner(llm, FakeExecutor([]), tracer)

    with pytest.raises(LLMUnavailable):
        runner.run(CASE.id)
    with pytest.raises(EvalAborted):
        runner.run(CASE.id)

    assert len(llm.calls) == 1
    assert tracer.traces[0].error is not None


def test_results_are_kept_per_case_for_the_report() -> None:
    sql = "SELECT 1"
    llm = FakeLLM(script=[*answer(sql), *answer(sql), *answer(sql)])
    executor = FakeExecutor([rows(*EXPECTED), rows(*EXPECTED), rows(("SP", 1))])
    runner = make_runner(llm, executor)

    runner.run(CASE.id)

    assert [attempt.correct for attempt in runner.results[CASE.id]] == [True, True, False]


def test_hit_rate_is_the_fraction_of_correct_attempts() -> None:
    attempts = [
        Attempt(True, "SELECT 1", None),
        Attempt(False, None, "erro"),
        Attempt(True, "SELECT 1", None),
    ]

    assert hit_rate(attempts) == pytest.approx(2 / 3)


def test_total_rate_counts_every_attempt_of_every_case() -> None:
    hit, miss = Attempt(True, "SELECT 1", None), Attempt(False, "SELECT 2", None)

    assert total_rate([[hit, hit, hit], [miss, miss, hit]]) == pytest.approx(4 / 6)


def test_total_rate_of_nothing_is_zero() -> None:
    assert total_rate([]) == 0


def test_first_run_is_named_baseline() -> None:
    now = datetime(2026, 12, 17, 14, 30, tzinfo=UTC)

    name = choose_run_name([], "gemini-x", now)

    assert name == "baseline-gemini-x-2026-12-17T14:30Z"


def test_later_runs_are_not_baseline() -> None:
    now = datetime(2026, 12, 18, 9, 0, tzinfo=UTC)

    name = choose_run_name(["baseline-gemini-x-2026-12-17T14:30Z"], "gemini-x", now)

    assert name == "run-gemini-x-2026-12-18T09:00Z"


def test_report_shows_rate_per_case_and_total() -> None:
    hit, miss = Attempt(True, "SELECT 1", None), Attempt(False, "SELECT 2", None)

    report = format_report({"a": [hit, hit, miss], "b": [hit, hit, hit]})

    assert report.splitlines() == [
        "a: 2/3 (67%)",
        "b: 3/3 (100%)",
        "total: 5/6 (83%)",
    ]


def test_json_rows_converts_decimal_and_date() -> None:
    converted = json_rows([(date(2025, 1, 1), Decimal("10.50"), "SP", 3, None)])

    assert converted == [["2025-01-01", 10.5, "SP", 3, None]]


def test_throttle_waits_only_from_the_second_call_on() -> None:
    slept: list[float] = []
    throttle = Throttle(interval=10, sleep=slept.append)

    throttle()
    throttle()
    throttle()

    assert slept == [10, 10]
