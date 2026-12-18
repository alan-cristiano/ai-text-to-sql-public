from datetime import date
from decimal import Decimal

from evals.compare import compare


def test_identical_rows_match() -> None:
    rows = [("SP", 42), ("RJ", 30)]

    assert compare(rows, list(rows), ordered=False)


def test_different_order_matches_when_not_ordered() -> None:
    expected = [("SP", 42), ("RJ", 30)]
    actual = [("RJ", 30), ("SP", 42)]

    assert compare(expected, actual, ordered=False)


def test_different_order_fails_when_ordered() -> None:
    expected = [("SP", 42), ("RJ", 30)]
    actual = [("RJ", 30), ("SP", 42)]

    assert not compare(expected, actual, ordered=True)


def test_same_order_matches_when_ordered() -> None:
    rows = [("SP", 42), ("RJ", 30)]

    assert compare(rows, list(rows), ordered=True)


def test_renamed_columns_match_because_only_values_are_compared() -> None:
    expected = [("Eletrônicos", Decimal("1500.00"))]
    actual = [("Eletrônicos", Decimal("1500.00"))]

    assert compare(expected, actual, ordered=False)


def test_rounding_difference_matches() -> None:
    expected = [("Livros", Decimal("123.46"))]
    actual = [("Livros", 123.456)]

    assert compare(expected, actual, ordered=False)


def test_integer_and_decimal_with_same_value_match() -> None:
    expected = [(2025, 10)]
    actual = [(Decimal("2025"), Decimal("10.00"))]

    assert compare(expected, actual, ordered=False)


def test_numeric_difference_above_rounding_fails() -> None:
    expected = [("Livros", Decimal("123.46"))]
    actual = [("Livros", Decimal("123.50"))]

    assert not compare(expected, actual, ordered=False)


def test_missing_row_fails() -> None:
    expected = [("SP", 42), ("RJ", 30)]
    actual = [("SP", 42)]

    assert not compare(expected, actual, ordered=False)


def test_extra_row_fails() -> None:
    expected = [("SP", 42)]
    actual = [("SP", 42), ("RJ", 30)]

    assert not compare(expected, actual, ordered=False)


def test_duplicated_row_is_not_the_same_set() -> None:
    expected = [("SP", 42), ("RJ", 30)]
    actual = [("SP", 42), ("SP", 42)]

    assert not compare(expected, actual, ordered=False)


def test_extra_column_fails() -> None:
    expected = [("SP", 42)]
    actual = [("SP", "São Paulo", 42)]

    assert not compare(expected, actual, ordered=False)


def test_swapped_columns_fail() -> None:
    expected = [("SP", 42)]
    actual = [(42, "SP")]

    assert not compare(expected, actual, ordered=False)


def test_dates_and_nulls_are_compared_as_is() -> None:
    expected = [(date(2025, 1, 1), None)]
    actual = [(date(2025, 1, 1), None)]

    assert compare(expected, actual, ordered=False)


def test_unordered_comparison_handles_mixed_types_and_nulls() -> None:
    expected = [(None, 1), ("SP", 2)]
    actual = [("SP", 2), (None, 1)]

    assert compare(expected, actual, ordered=False)


def test_empty_results_match() -> None:
    assert compare([], [], ordered=False)
