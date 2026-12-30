"""채점이 맞는지 확인한다. 답을 일부러 틀리게 만들어 점수가 그만큼 깎이는지 본다."""

from typing import Any

import pytest
from builders import ORDER, STATEMENT, document, row
from metrics import ComparisonScore, ExtractionScore, Found, score_comparison, score_extraction

from app.core.reconcile import reconcile
from app.core.schema import ExtractedDocument


def match(order: int | None, statement: int | None, *codes: str) -> dict[str, Any]:
    return {"order_line": order, "statement_line": statement, "codes": list(codes)}


def error(
    order: int | None, statement: int | None, *codes: str, check: str | None = None
) -> dict[str, Any]:
    return match(order, statement, *codes) | {"check": check}


def compare(
    order: ExtractedDocument | None,
    statement: ExtractedDocument | None,
    kind: str,
    matches: list[dict[str, Any]],
    errors: list[dict[str, Any]],
) -> ComparisonScore:
    score = ComparisonScore()
    result = reconcile(order, statement) if order and statement else None
    labels = {"type": kind, "matches": matches, "errors": errors}
    score_comparison(score, "세트", result, labels, lambda a, b: f"{a}-{b}")
    return score


def test_extraction_counts_each_wrong_value() -> None:
    label = document(ORDER, row("볼트", unit="EA"), row("너트", unit="EA"))
    actual = document(ORDER, row("볼트", unit="EA"), row("너트", "11", amount="1000"))
    score = ExtractionScore()
    score_extraction(score, "문서", actual, label)
    assert (score.fields["수량·단가·금액"].good, score.fields["수량·단가·금액"].total) == (5, 6)
    assert (score.fields["단위"].good, score.fields["단위"].total) == (1, 2)
    assert (score.fields["품목명·규격"].good, score.fields["품목명·규격"].total) == (4, 4)
    assert (score.fields["공급가액·세액·합계"].good, score.documents.good) == (3, 0)
    assert len(score.notes) == 2


def test_extraction_perfect_document() -> None:
    label = document(ORDER, row("볼트"))
    score = ExtractionScore()
    score_extraction(score, "문서", label, label)
    assert all(count.good == count.total for count in score.fields.values())
    assert score.documents.good == 1 and score.notes == []


def test_extraction_failure_counts_as_all_wrong() -> None:
    score = ExtractionScore()
    score_extraction(score, "문서", None, document(ORDER, row("볼트"), row("너트")))
    assert score.failed == 1
    assert [count.good for count in score.fields.values()] == [0] * 5
    assert score.fields["수량·단가·금액"].total == 6
    assert score.documents.total == 1


@pytest.mark.parametrize("names", [("볼트",), ("볼트", "너트", "와셔")])
def test_extraction_missing_or_extra_row(names: tuple[str, ...]) -> None:
    label = document(ORDER, row("볼트"), row("너트"))
    score = ExtractionScore()
    score_extraction(score, "문서", document(ORDER, *map(row, names)), label)
    count = score.fields["품목명·규격"]
    assert count.total - count.good == 2
    assert any("행 수가 다름" in note for note in score.notes)


def test_links_candidates_and_misses() -> None:
    order = document(ORDER, row("육각볼트 M8"), row("지퍼백"), row("락스"))
    statement = document(STATEMENT, row("육각볼트 M8"), row("지퍼팩"), row("표백제"))
    pairs = [match(n, n, "MATCH") for n in (1, 2, 3)]
    score = compare(order, statement, "normal", pairs, [])
    assert (score.pairs, score.linked, score.candidates, score.missed) == (3, 1, 1, 1)
    assert score.wrong_links == 0
    assert (score.item_alarms.good, score.item_alarms.total) == (2, 3)
    assert (score.set_alarms.good, score.set_alarms.total) == (1, 1)


def test_wrong_link_is_counted() -> None:
    order = document(ORDER, row("장갑"))
    score = compare(
        order,
        document(STATEMENT, row("장갑")),
        "substitute",
        [match(1, None, "MISSING"), match(None, 1, "EXTRA")],
        [error(1, 1, "MISSING", "EXTRA")],
    )
    assert score.wrong_links == 1 and score.pairs == 0
    assert score.errors["substitute"][Found.NO] == 1


@pytest.mark.parametrize(
    ("kind", "order", "statement", "matches", "injected"),
    [
        ("qty_diff", row("볼트"), row("볼트", "9"), [(1, 1)], error(1, 1, "QTY_DIFF")),
        ("price_diff", row("볼트"), row("볼트", "10", "90"), [(1, 1)], error(1, 1, "PRICE_DIFF")),
        (
            "unit_check",
            row("볼트", unit="EA"),
            row("볼트", unit="박스"),
            [(1, 1)],
            error(1, 1, "UNIT_CHECK"),
        ),
        (
            "amount_error",
            row("볼트"),
            row("볼트", amount="900"),
            [(1, 1)],
            error(1, 1, "AMOUNT_ERROR", check="line_amount"),
        ),
    ],
)
def test_error_found_only_when_shown(
    kind: str,
    order: dict[str, Any],
    statement: dict[str, Any],
    matches: list[tuple[int, int]],
    injected: dict[str, Any],
) -> None:
    labels = [match(*pair, *injected["codes"]) for pair in matches]
    found = compare(
        document(ORDER, order), document(STATEMENT, statement), kind, labels, [injected]
    )
    assert found.errors[kind][Found.YES] == 1 and str(found.found) == "1개 중 1개 (100.0%)"
    assert found.item_alarms.total == 0
    # 같은 정답인데 차이가 표시되지 않으면 놓친 것으로 센다
    same = compare(document(ORDER, order), document(STATEMENT, order), kind, labels, [injected])
    assert same.errors[kind][Found.NO] == 1


def test_missing_and_extra() -> None:
    order = document(ORDER, row("볼트"), row("장갑"))
    statement = document(STATEMENT, row("볼트"))
    labels = [match(1, 1, "MATCH"), match(2, None, "MISSING")]
    score = compare(order, statement, "missing", labels, [error(2, None, "MISSING")])
    assert score.errors["missing"][Found.YES] == 1
    assert (score.item_alarms.good, score.item_alarms.total) == (0, 1)

    order, statement = document(ORDER, row("볼트")), document(STATEMENT, row("볼트"), row("장갑"))
    labels = [match(1, 1, "MATCH"), match(None, 2, "EXTRA")]
    score = compare(order, statement, "extra", labels, [error(None, 2, "EXTRA")])
    assert score.errors["extra"][Found.YES] == 1


def test_error_shown_only_as_candidate() -> None:
    order, statement = document(ORDER, row("지퍼백")), document(STATEMENT, row("지퍼팩", "9"))
    score = compare(
        order, statement, "qty_diff", [match(1, 1, "QTY_DIFF")], [error(1, 1, "QTY_DIFF")]
    )
    assert score.errors["qty_diff"][Found.CANDIDATE] == 1
    assert score.found.good == 0


def test_total_error_and_uninjected_document_alarm() -> None:
    order = document(ORDER, row("볼트"))
    statement = document(STATEMENT, row("볼트"), total_amount="2000")
    labels = [match(1, 1, "MATCH")]
    injected = error(None, None, "AMOUNT_ERROR", check="total")
    score = compare(order, statement, "amount_error", labels, [injected])
    assert score.errors["amount_error"][Found.YES] == 1 and score.document_alarms == 0
    score = compare(order, statement, "normal", labels, [])
    assert score.document_alarms == 1


def test_unread_document_misses_everything() -> None:
    score = compare(
        None,
        document(STATEMENT, row("볼트", "9")),
        "qty_diff",
        [match(1, 1, "QTY_DIFF")],
        [error(1, 1, "QTY_DIFF")],
    )
    assert (score.failed_sets, score.missed, score.linked) == (1, 1, 0)
    assert score.errors["qty_diff"][Found.NO] == 1
