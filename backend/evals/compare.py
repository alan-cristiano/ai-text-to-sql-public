from collections import Counter
from collections.abc import Sequence
from decimal import Decimal
from typing import Any

_PLACES = Decimal("0.01")

Row = Sequence[Any]


def compare(expected: Sequence[Row], actual: Sequence[Row], *, ordered: bool) -> bool:
    expected_rows = [_normalize_row(row) for row in expected]
    actual_rows = [_normalize_row(row) for row in actual]
    if ordered:
        return expected_rows == actual_rows
    return Counter(expected_rows) == Counter(actual_rows)


def _normalize_row(row: Row) -> tuple[Any, ...]:
    return tuple(_normalize_value(value) for value in row)


def _normalize_value(value: Any) -> Any:
    if isinstance(value, bool) or not isinstance(value, int | float | Decimal):
        return value
    return Decimal(str(value)).quantize(_PLACES)
