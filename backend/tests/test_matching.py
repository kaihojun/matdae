import pytest
from builders import ORDER, STATEMENT, document, row

from app.core.matching import Matching, match_lines, similarity
from app.core.specs import parse_item


def match(order: list[str | None], statement: list[str | None]) -> Matching:
    return match_lines(
        document(ORDER, *map(row, order)).lines, document(STATEMENT, *map(row, statement)).lines
    )


def links(result: Matching) -> list[tuple[int, int]]:
    return [(pair.order_line, pair.statement_line) for pair in result.links]


def candidates(result: Matching) -> list[tuple[int, int]]:
    return [(pair.order_line, pair.statement_line) for pair in result.candidates]


def test_baseline_names_in_any_order() -> None:
    result = match(
        ["볼트 M8×30", "너트 M8", "평와셔 M8", "육각렌치 5mm"],
        ["육각렌치 5mm", "와셔 평 M8", "너트(M8)", "M8볼트 30mm"],
    )
    assert links(result) == [(1, 4), (2, 3), (3, 2), (4, 1)]
    assert candidates(result) == []


def test_different_length_is_never_linked() -> None:
    result = match(["볼트 M8×30"], ["볼트 M8×35"])
    assert (links(result), candidates(result)) == ([], [])


def test_similar_specs_find_their_own_pair() -> None:
    assert links(match(["볼트 M8×30", "볼트 M8×35"], ["볼트 M8×35", "볼트 M8×30"])) == [
        (1, 2),
        (2, 1),
    ]


@pytest.mark.parametrize(
    ("order", "statement"),
    [
        ("볼트 M8×30", "볼트 M8"),
        ("볼트 M8 SUS304", "볼트 M8 SUS316"),
        ("육각볼트 M8", "육각너트 M8"),
    ],
)
def test_unsure_pair_becomes_candidate(order: str, statement: str) -> None:
    result = match([order], [statement])
    assert (links(result), candidates(result)) == ([], [(1, 1)])


def test_unrelated_items_are_not_candidates() -> None:
    result = match(["볼트 M8"], ["너트 M8"])
    assert (links(result), candidates(result)) == ([], [])


def test_same_name_twice_is_left_to_person() -> None:
    result = match(["볼트 M8", "너트 M8"], ["볼트 M8", "볼트(M8)", "너트 M8"])
    assert links(result) == [(2, 3)]
    assert candidates(result) == [(1, 1), (1, 2)]


def test_linked_line_is_not_offered_again() -> None:
    result = match(["육각볼트 M8", "육각너트 M8"], ["육각볼트 M8"])
    assert (links(result), candidates(result)) == ([(1, 1)], [])


def test_unreadable_name_is_not_linked() -> None:
    result = match([None], [None])
    assert (links(result), candidates(result)) == ([], [])


def test_similarity_ignores_order() -> None:
    assert similarity(parse_item("평와셔"), parse_item("와셔 평")) == 1.0
    assert similarity(parse_item("평와셔"), parse_item("스프링와셔")) == 0.5
