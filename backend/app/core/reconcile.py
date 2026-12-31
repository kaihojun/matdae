"""발주서와 거래명세서를 비교한다. 틀렸다고 판정하지 않고 다른 부분만 알려준다."""

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from app.core.matching import NO_DECISIONS, Decisions, Fallback, Pair, match_lines
from app.core.schema import DocumentType, ExtractedDocument, ExtractedLine
from app.core.specs import normalize_unit
from app.core.validation import Validation, validate


class ResultCode(StrEnum):
    MATCH = "MATCH"
    QTY_DIFF = "QTY_DIFF"
    PRICE_DIFF = "PRICE_DIFF"
    MISSING = "MISSING"
    EXTRA = "EXTRA"
    UNIT_CHECK = "UNIT_CHECK"
    AMOUNT_ERROR = "AMOUNT_ERROR"


@dataclass(frozen=True)
class LineResult:
    """행 번호는 문서에서 몇 번째 품목 행인지이고 1부터 센다."""

    order_line: int | None
    statement_line: int | None
    codes: tuple[ResultCode, ...]
    """비교하지 못한 값만 있으면 비어 있을 수 있다."""
    unchecked: tuple[str, ...] = ()
    """값이 없어 비교하지 못한 항목. 있으면 MATCH가 되지 않는다."""
    quantity_diff: Decimal | None = None
    """명세서 수량 - 발주 수량. 다를 때만 있다."""
    unit_price_diff: Decimal | None = None
    """명세서 단가 - 발주 단가. 다를 때만 있다."""
    similarity: float | None = None


@dataclass(frozen=True)
class Reconciliation:
    lines: tuple[LineResult, ...]
    candidates: tuple[Pair, ...]
    order_validation: Validation
    statement_validation: Validation

    @property
    def needs_review(self) -> bool:
        """하나라도 다르거나 확인하지 못한 것이 있으면 True."""
        return (
            not self.lines
            or bool(self.candidates)
            or any(line.codes != (ResultCode.MATCH,) for line in self.lines)
            or any(
                validation.errors or validation.skipped
                for validation in (self.order_validation, self.statement_validation)
            )
        )


def reconcile(
    order: ExtractedDocument,
    statement: ExtractedDocument,
    fallback: Fallback | None = None,
    decisions: Decisions = NO_DECISIONS,
) -> Reconciliation:
    if order.raw.doc_type is not DocumentType.PURCHASE_ORDER:
        raise ValueError("첫 번째 문서가 발주서가 아닙니다")
    if statement.raw.doc_type is not DocumentType.DELIVERY_STATEMENT:
        raise ValueError("두 번째 문서가 거래명세서가 아닙니다")

    order_validation, statement_validation = validate(order), validate(statement)
    matching = match_lines(order.lines, statement.lines, fallback, decisions)
    results = [
        _compare(
            pair,
            order.lines[pair.order_line - 1],
            statement.lines[pair.statement_line - 1],
            order_validation.line_has_error(pair.order_line)
            or statement_validation.line_has_error(pair.statement_line),
        )
        for pair in matching.links
    ]

    pairs = (*matching.links, *matching.candidates)
    seen_order = {pair.order_line for pair in pairs}
    seen_statement = {pair.statement_line for pair in pairs}
    for number, line in enumerate(order.lines, start=1):
        if number not in seen_order:
            codes, unchecked = _alone(line, ResultCode.MISSING, order_validation, number)
            results.append(LineResult(number, None, codes, unchecked))
    for number, line in enumerate(statement.lines, start=1):
        if number not in seen_statement:
            codes, unchecked = _alone(line, ResultCode.EXTRA, statement_validation, number)
            results.append(LineResult(None, number, codes, unchecked))

    return Reconciliation(
        tuple(results), matching.candidates, order_validation, statement_validation
    )


def _alone(
    line: ExtractedLine, code: ResultCode, validation: Validation, number: int
) -> tuple[tuple[ResultCode, ...], tuple[str, ...]]:
    """상대가 없는 행. 품목명을 읽지 못했으면 없다고 단정하지 않는다."""
    has_name = bool((line.raw.item_name or line.raw.spec or "").strip())
    codes = [code] if has_name else []
    if validation.line_has_error(number):
        codes.append(ResultCode.AMOUNT_ERROR)
    return tuple(codes), () if has_name else ("item_name",)


def _compare(
    pair: Pair, order: ExtractedLine, statement: ExtractedLine, amount_error: bool
) -> LineResult:
    codes: list[ResultCode] = []
    unchecked: list[str] = []
    quantity_diff: Decimal | None = None
    unit_price_diff: Decimal | None = None

    order_unit, statement_unit = normalize_unit(order.raw.unit), normalize_unit(statement.raw.unit)
    if order_unit and statement_unit and order_unit != statement_unit:
        # 박스와 개처럼 단위가 다르면 수량과 단가를 바로 비교할 수 없다
        codes.append(ResultCode.UNIT_CHECK)
    else:
        quantity_diff = _difference(order.quantity, statement.quantity, "quantity", unchecked)
        unit_price_diff = _difference(
            order.unit_price, statement.unit_price, "unit_price", unchecked
        )
        if quantity_diff:
            codes.append(ResultCode.QTY_DIFF)
        if unit_price_diff:
            codes.append(ResultCode.PRICE_DIFF)
    if amount_error:
        codes.append(ResultCode.AMOUNT_ERROR)
    if not codes and not unchecked:
        codes.append(ResultCode.MATCH)
    return LineResult(
        order_line=pair.order_line,
        statement_line=pair.statement_line,
        codes=tuple(codes),
        unchecked=tuple(unchecked),
        quantity_diff=quantity_diff or None,
        unit_price_diff=unit_price_diff or None,
        similarity=pair.similarity,
    )


def _difference(
    order: Decimal | None, statement: Decimal | None, name: str, unchecked: list[str]
) -> Decimal | None:
    if order is None or statement is None:
        unchecked.append(name)
        return None
    return statement - order
