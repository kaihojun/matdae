"""정답과 비교해 점수를 센다. AI를 호출하지 않고 파일도 읽지 않는다.

행은 문서에서 몇 번째인지로 맞춘다. AI가 중간의 한 행을 빠뜨리면 그 뒤의 행도 틀린 것으로
세므로, 행 수가 다른 문서는 따로 표시한다.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from app.core.reconcile import LineResult, Reconciliation, ResultCode
from app.core.schema import ExtractedDocument
from app.core.validation import Check


@dataclass
class Count:
    good: int = 0
    total: int = 0

    def add(self, good: bool) -> None:
        self.good += good
        self.total += 1

    def __str__(self) -> str:
        if not self.total:
            return "해당 없음"
        return f"{self.total}개 중 {self.good}개 ({self.good / self.total:.1%})"


# 추출

LINE_FIELDS: dict[str, tuple[str, ...]] = {
    "수량·단가·금액": ("quantity", "unit_price", "amount"),
    "단위": ("unit",),
    "품목명·규격": ("item_name", "spec"),
}
DOCUMENT_FIELDS: dict[str, tuple[str, ...]] = {
    "공급가액·세액·합계": ("supply_amount", "tax_amount", "total_amount"),
    "문서 정보": ("doc_type", "document_no", "order_no", "date", "supplier", "buyer"),
}
_CONVERTED = {"quantity", "unit_price", "amount", "supply_amount", "tax_amount", "total_amount"}


@dataclass
class ExtractionScore:
    fields: dict[str, Count] = field(
        default_factory=lambda: {name: Count() for name in (*LINE_FIELDS, *DOCUMENT_FIELDS)}
    )
    documents: Count = field(default_factory=Count)
    """모든 값이 정답과 같은 문서."""
    failed: int = 0
    notes: list[str] = field(default_factory=list)


def _value(owner: Any, name: str) -> Any:
    return getattr(owner if name in _CONVERTED else owner.raw, name)


def score_extraction(
    score: ExtractionScore, name: str, actual: ExtractedDocument | None, label: ExtractedDocument
) -> None:
    """문서 1장을 채점해 더한다. 읽지 못한 문서(None)는 모든 값을 틀린 것으로 센다."""
    perfect = True

    def check(group: str, field_name: str, got: Any, want: Any, where: str) -> None:
        nonlocal perfect
        same = got is not None and want is not None
        same = same and _value(got, field_name) == _value(want, field_name)
        score.fields[group].add(same)
        if not same:
            perfect = False
            if actual is not None and got is not None and want is not None:
                score.notes.append(
                    f"{name} {where}{field_name}: 정답 {_value(want, field_name)}, "
                    f"읽은 값 {_value(got, field_name)}"
                )

    for group, names in DOCUMENT_FIELDS.items():
        for field_name in names:
            check(group, field_name, actual, label, "")
    lines = actual.lines if actual else ()
    for index in range(max(len(lines), len(label.lines))):
        got = lines[index] if index < len(lines) else None
        want = label.lines[index] if index < len(label.lines) else None
        for group, names in LINE_FIELDS.items():
            for field_name in names:
                check(group, field_name, got, want, f"{index + 1}행 ")
    if actual is None:
        score.failed += 1
        score.notes.append(f"{name}: 읽지 못함")
    elif len(lines) != len(label.lines):
        score.notes.append(f"{name}: 행 수가 다름. 정답 {len(label.lines)}, 읽은 행 {len(lines)}")
    score.documents.add(perfect)


# 대조


class Found(StrEnum):
    YES = "찾음"
    CANDIDATE = "후보로만 표시"
    NO = "놓침"


@dataclass
class ComparisonScore:
    pairs: int = 0
    """실제로 같은 품목인 쌍."""
    linked: int = 0
    candidates: int = 0
    """자동으로 잇지 않고 담당자에게 후보로 보여준 쌍."""
    missed: int = 0
    wrong_links: int = 0
    """서로 다른 품목을 이은 수. pairs와 별개로 센다."""
    errors: dict[str, dict[Found, int]] = field(default_factory=dict)
    """유형별로 넣은 오류를 찾았는지."""
    item_alarms: Count = field(default_factory=Count)
    """문제없는 품목 중 경고가 나온 것."""
    set_alarms: Count = field(default_factory=Count)
    """정상 세트 중 확인할 것이 있다고 나온 것."""
    document_alarms: int = 0
    """넣지 않았는데 나온 문서 전체의 계산 경고."""
    failed_sets: int = 0
    notes: list[str] = field(default_factory=list)

    @property
    def found(self) -> Count:
        return Count(
            sum(counts[Found.YES] for counts in self.errors.values()),
            sum(sum(counts.values()) for counts in self.errors.values()),
        )


NameOf = Callable[[int | None, int | None], str]


def score_comparison(
    score: ComparisonScore,
    name: str,
    result: Reconciliation | None,
    labels: Mapping[str, Any],
    describe: NameOf,
) -> None:
    """세트 1개를 채점해 더한다. 문서를 읽지 못해 대조하지 못했으면 result가 None이다."""
    pairs = {
        (match["order_line"], match["statement_line"]): match["codes"]
        for match in labels["matches"]
        if match["order_line"] is not None and match["statement_line"] is not None
    }
    results = result.lines if result else ()
    links = {(line.order_line, line.statement_line): line for line in results if _is_link(line)}
    candidates = (
        {(pair.order_line, pair.statement_line) for pair in result.candidates} if result else set()
    )
    if result is None:
        score.failed_sets += 1
        score.notes.append(f"{name}: 문서를 읽지 못해 대조하지 못함")

    for pair, codes in pairs.items():
        score.pairs += 1
        if pair in links:
            score.linked += 1
        elif pair in candidates:
            score.candidates += 1
            score.notes.append(f"{name} 후보로 남김: {describe(*pair)}")
        else:
            score.missed += 1
            if result:
                score.notes.append(f"{name} 연결 놓침: {describe(*pair)}")
        if codes == ["MATCH"] and result:
            line = links.get(pair)
            alarmed = line is None or line.codes != (ResultCode.MATCH,) or bool(line.unchecked)
            score.item_alarms.add(alarmed)
            if alarmed and line is not None:
                shown = ", ".join([*line.codes, *line.unchecked])
                score.notes.append(f"{name} 잘못된 경고: {describe(*pair)} → {shown}")
    for pair in links.keys() - pairs.keys():
        score.wrong_links += 1
        score.notes.append(f"{name} 잘못 연결: {describe(*pair)}")

    for error in labels["errors"]:
        status = _find(error, results, result, candidates)
        counts = score.errors.setdefault(labels["type"], dict.fromkeys(Found, 0))
        counts[status] += 1
        if status is not Found.YES:
            score.notes.append(f"{name} 오류 {status}: {', '.join(error['codes'])}")

    if result:
        if labels["type"] == "normal":
            score.set_alarms.add(result.needs_review)
        injected = {error["check"] for error in labels["errors"]}
        for validation in (result.order_validation, result.statement_validation):
            for wrong in validation.errors:
                if wrong.line is None and not (
                    validation is result.statement_validation and wrong.check in injected
                ):
                    score.document_alarms += 1
                    score.notes.append(f"{name} 넣지 않은 계산 경고: {wrong.check}")


def _is_link(line: LineResult) -> bool:
    return line.order_line is not None and line.statement_line is not None


def _find(
    error: Mapping[str, Any],
    results: Sequence[LineResult],
    result: Reconciliation | None,
    candidates: set[tuple[int, int]],
) -> Found:
    """넣은 오류를 맞는 행에서 맞는 코드로 찾았는지."""
    if result is None:
        return Found.NO
    order_line, statement_line = error["order_line"], error["statement_line"]
    if error["check"] == Check.TOTAL:
        checks = {wrong.check for wrong in result.statement_validation.errors}
        return Found.YES if Check.TOTAL in checks else Found.NO

    def shown(code: str, order: int | None, statement: int | None) -> bool:
        return any(
            code in line.codes and (line.order_line, line.statement_line) == (order, statement)
            for line in results
        )

    if error["check"] == Check.LINE_AMOUNT:
        # 명세서 안의 계산이므로 발주 행과 이어졌는지는 따지지 않는다
        found = any(
            ResultCode.AMOUNT_ERROR in line.codes and line.statement_line == statement_line
            for line in results
        )
    elif error["codes"] == ["MISSING", "EXTRA"]:
        found = shown("MISSING", order_line, None) and shown("EXTRA", None, statement_line)
    else:
        (code,) = error["codes"]
        found = shown(code, order_line, statement_line)
    if found:
        return Found.YES
    near = any(order == order_line or stated == statement_line for order, stated in candidates)
    return Found.CANDIDATE if near else Found.NO
