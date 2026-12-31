import pytest
from builders import ORDER, STATEMENT, document, row

from app.core.matching import Decisions, Fallback, Matching, match_lines, similarity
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


def _fallback(*same: tuple[str, str]) -> Fallback:
    """정해 둔 이름 쌍만 비슷하다고 답하는 가짜 유사도."""
    return Fallback(lambda a, b: 0.95 if (a.name, b.name) in same else 0.1, 0.9, 0.8)


def test_fallback_links_only_what_rules_left() -> None:
    order = document(ORDER, row("PP밴드 15mm"), row("볼트 M8")).lines
    statement = document(STATEMENT, row("볼트 M8"), row("피피밴드 15mm")).lines
    assert [(p.order_line, p.statement_line) for p in match_lines(order, statement).links] == [
        (2, 1)
    ]
    result = match_lines(order, statement, _fallback(("pp밴드", "피피밴드")))
    assert [(p.order_line, p.statement_line) for p in result.links] == [(1, 2), (2, 1)]
    assert result.candidates == ()


def test_fallback_never_links_different_specs() -> None:
    order = document(ORDER, row("PP밴드 15mm")).lines
    fallback = _fallback(("pp밴드", "피피밴드"))
    different = document(STATEMENT, row("피피밴드 16mm")).lines
    assert match_lines(order, different, fallback) == Matching((), ())
    # 한쪽에만 규격이 있으면 뜻이 같아도 후보로만 남긴다
    unsure = match_lines(order, document(STATEMENT, row("피피밴드")).lines, fallback)
    assert unsure.links == () and len(unsure.candidates) == 1


def test_fallback_tie_is_not_linked() -> None:
    order = document(ORDER, row("PP밴드")).lines
    statement = document(STATEMENT, row("피피밴드"), row("결속밴드끈")).lines
    fallback = _fallback(("pp밴드", "피피밴드"), ("pp밴드", "결속밴드끈"))
    result = match_lines(order, statement, fallback)
    assert result.links == () and len(result.candidates) == 2


def test_person_decides_before_rules() -> None:
    order = document(ORDER, row("드릴비트 6mm"), row("너트 M8")).lines
    statement = document(STATEMENT, row("기리 6mm"), row("너트 M8"), row("너트 M8 ")).lines
    before = match_lines(order, statement)
    assert before.links == () and len(before.candidates) == 2

    after = match_lines(
        order, statement, decisions=Decisions(frozenset({(1, 1)}), frozenset({(2, 3)}))
    )
    assert [(pair.order_line, pair.statement_line) for pair in after.links] == [(1, 1), (2, 2)]
    assert after.candidates == ()


def test_rejected_pair_is_not_linked_again() -> None:
    order = document(ORDER, row("너트 M8")).lines
    statement = document(STATEMENT, row("너트 M8")).lines
    rejected = Decisions(rejected=frozenset({(1, 1)}))
    always = Fallback(lambda a, b: 1.0, 0.95, 0.94)
    result = match_lines(order, statement, always, rejected)
    assert result.links == result.candidates == ()


def test_one_row_cannot_have_two_partners() -> None:
    order = document(ORDER, row("너트 M8")).lines
    statement = document(STATEMENT, row("너트 M8"), row("볼트 M8")).lines
    with pytest.raises(ValueError, match="여러 행"):
        match_lines(order, statement, decisions=Decisions(frozenset({(1, 1), (1, 2)})))
