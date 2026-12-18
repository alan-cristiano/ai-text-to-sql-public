import pytest

from app.sql_guard import validate_select
from evals.dataset import EvalCase, load_dataset

CASES = load_dataset()


def test_dataset_has_10_cases_with_unique_ids() -> None:
    assert len(CASES) == 10
    assert len({case.id for case in CASES}) == 10


def test_every_case_has_question_and_sql() -> None:
    for case in CASES:
        assert case.question.strip()
        assert case.sql.strip()


@pytest.mark.parametrize("case", CASES, ids=[case.id for case in CASES])
def test_reference_sql_passes_the_guard(case: EvalCase) -> None:
    validate_select(case.sql)


@pytest.mark.parametrize(
    "case", [c for c in CASES if c.ordered], ids=[c.id for c in CASES if c.ordered]
)
def test_ordered_cases_have_order_by(case: EvalCase) -> None:
    assert "ORDER BY" in case.sql.upper()
