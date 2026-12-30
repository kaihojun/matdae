from decimal import Decimal

import pytest

from app.core.parsing import NumberFormatError, parse_decimal


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("100", "100"),
        ("2,500", "2500"),
        ("1,234,567", "1234567"),
        ("₩59,400", "59400"),
        ("58,850원", "58850"),
        (" 0.1 ", "0.1"),
        ("1,000.25", "1000.25"),
        ("-500", "-500"),
        ("0", "0"),
    ],
)
def test_number(text: str, expected: str) -> None:
    assert parse_decimal(text) == Decimal(expected)


@pytest.mark.parametrize("text", [None, "", "  "])
def test_blank_is_none(text: str | None) -> None:
    assert parse_decimal(text) is None


@pytest.mark.parametrize(
    "text", ["백", "100EA", "1,00", "12,34,567", "1.2.3", "1e3", "NaN", "원", "10 20", "-"]
)
def test_unclear_number_is_error(text: str) -> None:
    with pytest.raises(NumberFormatError):
        parse_decimal(text)
