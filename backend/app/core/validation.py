"""문서 안의 계산이 맞는지 확인한다.

어긋나도 AI가 잘못 읽은 것인지 원본이 틀린 것인지는 알 수 없다. 차이만 알려준다.
"""

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from app.core.schema import ExtractedDocument

TAX_RATE = Decimal("0.1")
TAX_TOLERANCE = Decimal(1)


class Check(StrEnum):
    LINE_AMOUNT = "line_amount"
    """수량 × 단가 = 금액"""
    SUPPLY_SUM = "supply_sum"
    """품목 금액의 합 = 공급가액"""
    TOTAL = "total"
    """공급가액 + 세액 = 합계"""
    TAX = "tax"
    """세액 = 공급가액의 10%"""


@dataclass(frozen=True)
class AmountError:
    check: Check
    line: int | None
    """몇 번째 품목 행인지. 1부터 센다. 문서 전체의 계산이면 None."""
    expected: Decimal
    actual: Decimal


@dataclass(frozen=True)
class Validation:
    errors: tuple[AmountError, ...]
    skipped: tuple[tuple[Check, int | None], ...]
    """값이 없어 확인하지 못한 계산과 행 번호."""

    def line_has_error(self, line: int) -> bool:
        return any(error.line == line for error in self.errors)


def validate(document: ExtractedDocument) -> Validation:
    errors: list[AmountError] = []
    skipped: list[tuple[Check, int | None]] = []

    def check(
        kind: Check,
        expected: Decimal | None,
        actual: Decimal | None,
        line: int | None = None,
        tolerance: Decimal = Decimal(0),
    ) -> None:
        if expected is None or actual is None:
            skipped.append((kind, line))
        elif abs(expected - actual) > tolerance:
            errors.append(AmountError(kind, line, expected, actual))

    for number, item in enumerate(document.lines, start=1):
        product = (
            None
            if item.quantity is None or item.unit_price is None
            else item.quantity * item.unit_price
        )
        check(Check.LINE_AMOUNT, product, item.amount, number)

    amounts = [item.amount for item in document.lines if item.amount is not None]
    complete = bool(amounts) and len(amounts) == len(document.lines)
    supply, tax = document.supply_amount, document.tax_amount
    check(Check.SUPPLY_SUM, sum(amounts, Decimal(0)) if complete else None, supply)
    check(
        Check.TOTAL, None if supply is None or tax is None else supply + tax, document.total_amount
    )
    check(Check.TAX, None if supply is None else supply * TAX_RATE, tax, tolerance=TAX_TOLERANCE)
    return Validation(tuple(errors), tuple(skipped))
