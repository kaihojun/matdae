"""발주 행과 명세 행을 규칙만으로 1:1 연결한다."""

from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from app.core.schema import ExtractedLine
from app.core.specs import ParsedItem, SpecRelation, compare_specs, parse_item

RULES_VERSION = "r3"
"""규격 해석, 유사도, 기준값을 바꾸면 올린다. 평가 결과에 함께 적는다."""

# 임시 값이다. 4단계에서 개발용 세트로 조정한다 (docs/decisions.md)
AUTO_THRESHOLD = 0.8
CANDIDATE_THRESHOLD = 0.6

# 규칙으로 잇지 못한 행을 품목명의 뜻(임베딩)으로 이을 때의 기준.
# 개발용 세트에서 이어야 할 쌍(0.966 이상)과 이으면 안 되는 쌍(0.932 이하)의 가운데로 정했다
MEANING_AUTO_THRESHOLD = 0.95
MEANING_CANDIDATE_THRESHOLD = 0.94


@dataclass(frozen=True)
class Pair:
    """행 번호는 문서에서 몇 번째 품목 행인지이고 1부터 센다."""

    order_line: int
    statement_line: int
    similarity: float


@dataclass(frozen=True)
class Matching:
    links: tuple[Pair, ...]
    """자동으로 확정한 연결."""
    candidates: tuple[Pair, ...]
    """담당자가 골라야 하는 후보. 한 행이 여러 후보에 나올 수 있다."""


@dataclass(frozen=True)
class Fallback:
    """규칙으로 잇지 못한 행에만 쓰는 다른 유사도. 규격이 다르면 잇지 않는 규칙은 같다."""

    similarity: Callable[[ParsedItem, ParsedItem], float]
    auto_threshold: float
    candidate_threshold: float


@dataclass(frozen=True)
class Decisions:
    """담당자가 정한 (발주 행, 명세 행). 규칙과 임베딩보다 먼저 따른다."""

    linked: frozenset[tuple[int, int]] = frozenset()
    rejected: frozenset[tuple[int, int]] = frozenset()


NO_DECISIONS = Decisions()


def similarity(left: ParsedItem, right: ParsedItem) -> float:
    """순서와 상관없이 같은 글자가 겹치는 비율. 0에서 1 사이."""
    a, b = Counter(left.name), Counter(right.name)
    total = a.total() + b.total()
    if total == 0:
        # 이름 없이 규격만 적힌 품목끼리는 규격으로만 판단한다
        return 1.0 if left.specs and right.specs else 0.0
    return 2 * (a & b).total() / total


def match_lines(
    order: Sequence[ExtractedLine],
    statement: Sequence[ExtractedLine],
    fallback: Fallback | None = None,
    decisions: Decisions = NO_DECISIONS,
) -> Matching:
    left = [parse_item(line.raw.item_name, line.raw.spec) for line in order]
    right = [parse_item(line.raw.item_name, line.raw.spec) for line in statement]

    chosen = [Pair(i, j, similarity(left[i - 1], right[j - 1])) for i, j in decisions.linked]
    chosen_order = {pair.order_line for pair in chosen}
    chosen_statement = {pair.statement_line for pair in chosen}
    if len(chosen_order) != len(chosen) or len(chosen_statement) != len(chosen):
        raise ValueError("한 행을 여러 행과 연결할 수 없습니다")

    possible: list[Pair] = []
    automatic: list[Pair] = []
    for i, a in enumerate(left, start=1):
        for j, b in enumerate(right, start=1):
            if i in chosen_order or j in chosen_statement or (i, j) in decisions.rejected:
                continue
            relation = compare_specs(a, b)
            pair = Pair(i, j, similarity(a, b))
            if relation is SpecRelation.CONFLICT or pair.similarity < CANDIDATE_THRESHOLD:
                continue
            possible.append(pair)
            if relation is SpecRelation.SAME and pair.similarity >= AUTO_THRESHOLD:
                automatic.append(pair)

    links = chosen + _link(automatic)
    linked_order = {pair.order_line for pair in links}
    linked_statement = {pair.statement_line for pair in links}
    if fallback:
        extra: list[Pair] = []
        for i, a in enumerate(left, start=1):
            for j, b in enumerate(right, start=1):
                if i in linked_order or j in linked_statement or (i, j) in decisions.rejected:
                    continue
                relation = compare_specs(a, b)
                if relation is SpecRelation.CONFLICT:
                    continue
                pair = Pair(i, j, fallback.similarity(a, b))
                if pair.similarity >= fallback.candidate_threshold and not any(
                    (known.order_line, known.statement_line) == (i, j) for known in possible
                ):
                    possible.append(pair)
                if relation is SpecRelation.SAME and pair.similarity >= fallback.auto_threshold:
                    extra.append(pair)
        added = _link(extra)
        links += added
        linked_order |= {pair.order_line for pair in added}
        linked_statement |= {pair.statement_line for pair in added}
    candidates = [
        pair
        for pair in possible
        if pair.order_line not in linked_order and pair.statement_line not in linked_statement
    ]
    return Matching(
        tuple(sorted(links, key=lambda pair: pair.order_line)),
        tuple(sorted(candidates, key=lambda pair: (pair.order_line, -pair.similarity))),
    )


def _link(pairs: Sequence[Pair]) -> list[Pair]:
    """점수가 높은 쌍부터 연결한다. 같은 점수의 상대가 둘 이상인 행은 확정하지 않는다."""
    links: list[Pair] = []
    used_order: set[int] = set()
    used_statement: set[int] = set()
    for score in sorted({pair.similarity for pair in pairs}, reverse=True):
        level = [
            pair
            for pair in pairs
            if pair.similarity == score
            and pair.order_line not in used_order
            and pair.statement_line not in used_statement
        ]
        order_count = Counter(pair.order_line for pair in level)
        statement_count = Counter(pair.statement_line for pair in level)
        for pair in level:
            if order_count[pair.order_line] == 1 and statement_count[pair.statement_line] == 1:
                links.append(pair)
            # 동점이라 확정하지 못한 행도 더 낮은 점수의 상대와 자동으로 잇지 않는다
            used_order.add(pair.order_line)
            used_statement.add(pair.statement_line)
    return links
