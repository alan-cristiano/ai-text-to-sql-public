import os
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

import psycopg

from app.agent import AskError, Executor, run_agent
from app.config import get_settings
from app.llm import LLM, GeminiLLM, LLMUnavailable
from app.prompts import LOCAL_PROMPTS, Prompt, load_prompts
from app.schema import get_schema_text
from app.sql_guard import execute_readonly, validate_select
from app.tracing import (
    DatasetItemSpec,
    LangfuseTracer,
    Observation,
    TracedLLM,
    Tracer,
    make_tracer,
    traced_executor,
)
from evals.compare import compare
from evals.dataset import EvalCase, load_dataset

DATASET_NAME = "text-to-sql-evals"
ATTEMPTS = 3
DEFAULT_INTERVAL_SECONDS = 10.0 
ITEM_SCORE = "acerto"
RUN_SCORE = "taxa_total"

Rows = Sequence[Sequence[Any]]


class EvalAborted(Exception):
    """O LLM ficou indisponível num caso anterior: os demais nem chamam o LLM."""


@dataclass(frozen=True)
class Attempt:
    correct: bool
    sql: str | None  
    error: str | None


@dataclass
class Throttle:

    interval: float
    sleep: Callable[[float], None] = time.sleep
    _called: bool = False

    def __call__(self) -> None:
        if self._called:
            self.sleep(self.interval)
        self._called = True


@dataclass
class EvalRunner:

    cases: Mapping[str, EvalCase]
    expected: Mapping[str, Rows]
    llm: LLM
    conn: psycopg.Connection
    schema: str
    tracer: Tracer
    run_name: str
    wait: Callable[[], None]
    prompt: Prompt = LOCAL_PROMPTS.agent
    execute: Executor = execute_readonly
    results: dict[str, list[Attempt]] = field(default_factory=dict)
    unavailable: str | None = None

    def run(self, case_id: str) -> dict[str, Any]:
        if self.unavailable is not None:
            raise EvalAborted(f"LLM indisponível: {self.unavailable}")
        case = self.cases[case_id]
        trace = self.tracer.start_trace(
            "eval", session_id=self.run_name, input={"question": case.question}
        )
        attempts: list[Attempt] = []
        try:
            for number in range(1, ATTEMPTS + 1):
                self.wait()
                attempts.append(self._attempt(case, trace.span(f"tentativa-{number}")))
        except LLMUnavailable as error:
            self.unavailable = str(error)
            trace.end(error=f"LLM indisponível: {error}")
            raise
        self.results[case_id] = attempts
        output = {
            "acertos": sum(attempt.correct for attempt in attempts),
            "tentativas": len(attempts),
            "sqls": [attempt.sql for attempt in attempts],
            "erros": [attempt.error for attempt in attempts],
        }
        trace.end(output=output)
        return output

    def _attempt(self, case: EvalCase, span: Observation) -> Attempt:
        try:
            agent = run_agent(
                case.question,
                TracedLLM(self.llm, span),
                self.conn,
                self.schema,
                execute=traced_executor(self.execute, span),
                prompt=self.prompt,
            )
        except AskError as error:
            message = f"{error.code}: {error.message}"
            span.end(error=message)
            if error.code == "llm_unavailable":  # cota ou serviço fora: não é erro do modelo
                raise LLMUnavailable(error.message) from error
            return Attempt(correct=False, sql=None, error=message)
        correct = compare(self.expected[case.id], agent.result.rows, ordered=case.ordered)
        span.end(output={"sql": agent.sql, "correto": correct})
        return Attempt(correct=correct, sql=agent.sql, error=None)


def hit_rate(attempts: Sequence[Attempt]) -> float:
    return sum(attempt.correct for attempt in attempts) / len(attempts) if attempts else 0.0


def total_rate(results: Iterable[Sequence[Attempt]]) -> float:
    return hit_rate([attempt for attempts in results for attempt in attempts])


def choose_run_name(existing: Iterable[str], model: str, now: datetime) -> str:
    prefix = "run" if any(name.startswith("baseline-") for name in existing) else "baseline"
    return f"{prefix}-{model}-{now.astimezone(UTC):%Y-%m-%dT%H:%MZ}"


def format_report(results: Mapping[str, Sequence[Attempt]]) -> str:
    lines = [_rate_line(case_id, attempts) for case_id, attempts in results.items()]
    lines.append(_rate_line("total", [a for attempts in results.values() for a in attempts]))
    return "\n".join(lines)


def _rate_line(label: str, attempts: Sequence[Attempt]) -> str:
    hits = sum(attempt.correct for attempt in attempts)
    return f"{label}: {hits}/{len(attempts)} ({hit_rate(attempts):.0%})"


def json_rows(rows: Rows) -> list[list[Any]]:
    return [[_json_value(value) for value in row] for row in rows]


def _json_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, date):
        return value.isoformat()
    return value


def _interval_seconds() -> float:
    raw = os.environ.get("EVAL_INTERVAL_SECONDS", "").strip()
    return float(raw) if raw else DEFAULT_INTERVAL_SECONDS


def main() -> int:
    settings = get_settings()
    tracer = make_tracer(settings)
    if not isinstance(tracer, LangfuseTracer):
        print("erro: defina LANGFUSE_ENABLED=true e as chaves do Langfuse no .env", file=sys.stderr)
        return 1
    llm = GeminiLLM(settings.gemini_api_key, settings.gemini_model)
    cases = load_dataset()
    try:
        with psycopg.connect(settings.readonly_database_url, autocommit=True) as conn:
            expected = {
                case.id: execute_readonly(conn, validate_select(case.sql)).rows for case in cases
            }
            tracer.sync_dataset(
                DATASET_NAME,
                [
                    DatasetItemSpec(
                        id=f"{DATASET_NAME}/{case.id}",
                        input={"case_id": case.id, "question": case.question},
                        expected_output={"sql": case.sql, "rows": json_rows(expected[case.id])},
                        metadata={"ordered": case.ordered},
                    )
                    for case in cases
                ],
            )
            run_name = choose_run_name(
                tracer.experiment_names(DATASET_NAME), settings.gemini_model, datetime.now(UTC)
            )
            prompts = load_prompts(tracer)
            runner = EvalRunner(
                cases={case.id: case for case in cases},
                expected=expected,
                llm=llm,
                conn=conn,
                schema=get_schema_text(conn),
                tracer=tracer,
                run_name=run_name,
                wait=Throttle(_interval_seconds()),
                prompt=prompts.agent,
            )
            print(f"run {run_name}: {len(cases)} perguntas x {ATTEMPTS} tentativas")
            summary = tracer.run_experiment(
                dataset_name=DATASET_NAME,
                run_name=run_name,
                metadata={"model": settings.gemini_model, "prompts": prompts.versions()},
                task=lambda item_input: runner.run(item_input["case_id"]),
                item_score=(ITEM_SCORE, lambda output: output["acertos"] / output["tentativas"]),
                run_score=(RUN_SCORE, lambda: total_rate(runner.results.values())),
            )
    finally:
        tracer.shutdown()

    print(format_report(runner.results))  
    if summary.url:
        print(f"Langfuse: {summary.url}")
    if summary.completed < len(cases):
        print(
            f"run incompleto: {summary.completed}/{len(cases)} perguntas terminaram"
            + (f" (LLM indisponível: {runner.unavailable})" if runner.unavailable else "")
            + ". Apague esse run na UI do Langfuse antes de rodar de novo se ele for o baseline.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
