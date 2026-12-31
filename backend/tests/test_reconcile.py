import json
from decimal import Decimal
from typing import Any

import pytest
from builders import ORDER, STATEMENT, document, row
from conftest import SAMPLES
from test_recorded import FIXTURES

from app.cli import DEFAULT_MODEL, load_label, saved_answer
from app.core.reconcile import LineResult, Reconciliation, ResultCode, reconcile
from app.core.schema import ExtractedDocument
from app.core.validation import Check
from app.llm.base import LlmResponse, Usage, parse_response

R = ResultCode


def compare(order: list[dict[str, Any]], statement: list[dict[str, Any]]) -> Reconciliation:
    return reconcile(document(ORDER, *order), document(STATEMENT, *statement))


def only(result: Reconciliation) -> LineResult:
    [line] = result.lines
    return line


def from_label(name: str) -> ExtractedDocument:
    label = load_label(SAMPLES / "baseline" / f"{name}.pdf")
    assert label is not None
    return label


def from_recorded(name: str) -> ExtractedDocument:
    text = saved_answer(FIXTURES / DEFAULT_MODEL / f"baseline_{name}.json")
    return parse_response(LlmResponse(text, True, Usage(0, 0), {}))


@pytest.mark.parametrize("load", [from_label, from_recorded])
def test_baseline(load: Any) -> None:
    result = reconcile(load("purchase_order"), load("delivery_statement"))
    expected = json.loads((SAMPLES / "baseline" / "labels.json").read_text(encoding="utf-8"))
    assert [
        {"order_line": r.order_line, "statement_line": r.statement_line, "codes": list(r.codes)}
        for r in result.lines
    ] == expected["matches"]
    codes = [code for line in result.lines for code in line.codes]
    assert sorted(codes) == [R.MATCH, R.MATCH, R.PRICE_DIFF, R.QTY_DIFF]
    assert result.lines[0].quantity_diff == Decimal(-10)
    assert result.lines[2].unit_price_diff == Decimal(5)
    assert result.candidates == ()
    assert result.order_validation.errors == result.statement_validation.errors == ()
    assert result.needs_review


def test_all_match_needs_no_review() -> None:
    result = compare([row("볼트 M8", unit="EA")], [row("M8 볼트", unit="개")])
    assert only(result).codes == (R.MATCH,)
    assert not result.needs_review


def test_quantity_and_price_both_differ() -> None:
    line = only(compare([row("볼트", "10", "100")], [row("볼트", "8", "120")]))
    assert line.codes == (R.QTY_DIFF, R.PRICE_DIFF)
    assert (line.quantity_diff, line.unit_price_diff) == (Decimal(-2), Decimal(20))


def test_missing_and_extra() -> None:
    result = compare([row("볼트"), row("너트")], [row("볼트"), row("육각렌치")])
    assert [(r.order_line, r.statement_line, r.codes) for r in result.lines] == [
        (1, 1, (R.MATCH,)),
        (2, None, (R.MISSING,)),
        (None, 2, (R.EXTRA,)),
    ]


def test_substitute_is_missing_and_extra() -> None:
    result = compare([row("볼트 M8×30")], [row("볼트 M8×35")])
    assert [r.codes for r in result.lines] == [(R.MISSING,), (R.EXTRA,)]


def test_different_unit_is_not_compared() -> None:
    line = only(compare([row("볼트", "2", unit="박스")], [row("볼트", "200", "1", unit="EA")]))
    assert line.codes == (R.UNIT_CHECK,)
    assert line.quantity_diff is None and line.unit_price_diff is None


def test_unit_on_one_side_only_is_compared() -> None:
    assert only(compare([row("볼트", unit="EA")], [row("볼트")])).codes == (R.MATCH,)


@pytest.mark.parametrize("wrong_side", ["order", "statement"])
def test_amount_error_in_line(wrong_side: str) -> None:
    good, bad = row("볼트"), row("볼트", amount="999")
    result = compare([bad], [good]) if wrong_side == "order" else compare([good], [bad])
    assert only(result).codes == (R.AMOUNT_ERROR,)


def test_amount_error_with_other_codes() -> None:
    result = compare([row("볼트")], [row("볼트", "9", amount="1"), row("너트", amount="1")])
    assert [r.codes for r in result.lines] == [
        (R.QTY_DIFF, R.AMOUNT_ERROR),
        (R.EXTRA, R.AMOUNT_ERROR),
    ]


def test_wrong_total_needs_review_even_if_lines_match() -> None:
    result = reconcile(
        document(ORDER, row("볼트")), document(STATEMENT, row("볼트"), total_amount="9999")
    )
    assert only(result).codes == (R.MATCH,)
    assert [error.check for error in result.statement_validation.errors] == [Check.TOTAL]
    assert result.needs_review


def test_unreadable_value_is_not_match() -> None:
    line = only(compare([row("볼트")], [row("볼트", None)]))
    assert (line.codes, line.unchecked) == ((), ("quantity",))


def test_unreadable_name_is_not_called_missing() -> None:
    line = only(compare([row(None)], []))
    assert (line.codes, line.unchecked) == ((), ("item_name",))


def test_candidates_are_not_called_missing_or_extra() -> None:
    result = compare([row("볼트 M8×30")], [row("볼트 M8")])
    assert result.lines == ()
    assert len(result.candidates) == 1
    assert result.needs_review


def test_empty_documents_need_review() -> None:
    assert compare([], []).needs_review


def test_swapped_documents_are_rejected() -> None:
    with pytest.raises(ValueError, match="발주서가 아닙니다"):
        reconcile(document(STATEMENT, row("볼트")), document(ORDER, row("볼트")))


def test_same_unit_in_another_notation_is_compared() -> None:
    line = only(compare([row("로프", "2", unit="롤")], [row("로프", "3", unit="ROLL")]))
    assert line.codes == (R.QTY_DIFF,)


def test_other_size_is_not_the_ordered_item() -> None:
    """L을 발주했는데 M이 오면 수량과 단가가 같아도 일치가 아니다."""
    result = compare([row("니트릴장갑 L", "10")], [row("니트릴 장갑 M", "10")])
    assert [line.codes for line in result.lines] == [(R.MISSING,), (R.EXTRA,)]
    assert not result.candidates
