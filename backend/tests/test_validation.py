from decimal import Decimal

import pytest
from builders import ORDER, document, row

from app.core.schema import RawDocument, to_extracted
from app.core.validation import AmountError, Check, validate


def test_correct_document() -> None:
    result = validate(document(ORDER, row("볼트", "100", "150"), row("너트", "100", "80")))
    assert (result.errors, result.skipped) == ((), ())


def test_line_amount() -> None:
    result = validate(document(ORDER, row("볼트"), row("너트", "10", "100", amount="1001")))
    assert result.errors == (AmountError(Check.LINE_AMOUNT, 2, Decimal(1000), Decimal(1001)),)
    assert result.line_has_error(2) and not result.line_has_error(1)


def test_supply_sum_total_and_tax_are_separate() -> None:
    result = validate(
        document(ORDER, row("볼트"), supply_amount="2000", tax_amount="300", total_amount="2000")
    )
    assert [(error.check, error.expected, error.actual) for error in result.errors] == [
        (Check.SUPPLY_SUM, 1000, 2000),
        (Check.TOTAL, 2300, 2000),
        (Check.TAX, 200, 300),
    ]


@pytest.mark.parametrize(
    ("tax", "ok"), [("101", True), ("100", True), ("99", True), ("102", False), ("98", False)]
)
def test_tax_allows_one_won(tax: str, ok: bool) -> None:
    total = str(1000 + int(tax))
    result = validate(document(ORDER, row("볼트"), tax_amount=tax, total_amount=total))
    assert (result.errors == ()) is ok


def test_decimal_quantity_has_no_float_error() -> None:
    line = row("전선", amount="0") | {"quantity": "0.1", "unit_price": "3", "amount": "0.3"}
    base = document(ORDER, row("전선")).raw.model_dump()
    values = base | {
        "lines": [line],
        "supply_amount": "0.3",
        "tax_amount": "0.03",
        "total_amount": "0.33",
    }
    assert validate(to_extracted(RawDocument.model_validate(values))).errors == ()


def test_missing_values_are_skipped_not_guessed() -> None:
    result = validate(document(ORDER, row("볼트", None), row("너트"), tax_amount=None))
    assert result.errors == ()
    assert result.skipped == (
        (Check.LINE_AMOUNT, 1),
        (Check.SUPPLY_SUM, None),
        (Check.TOTAL, None),
        (Check.TAX, None),
    )


def test_empty_document_is_skipped() -> None:
    assert (Check.SUPPLY_SUM, None) in validate(document(ORDER)).skipped
