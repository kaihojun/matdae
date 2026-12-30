from decimal import Decimal

import pytest

from app.core.specs import SpecKind, SpecRelation, compare_specs, normalize_unit, parse_item

T, P, L, W = SpecKind.THREAD, SpecKind.PITCH, SpecKind.LENGTH, SpecKind.WEIGHT


@pytest.mark.parametrize(
    ("text", "name", "specs"),
    [
        ("볼트 M8×30", "볼트", {T: ["8"], L: ["30"]}),
        ("M8볼트 30mm", "볼트", {T: ["8"], L: ["30"]}),
        ("볼트(m8 X 30㎜)", "볼트", {T: ["8"], L: ["30"]}),
        ("Ｍ８*3cm 볼트", "볼트", {T: ["8"], L: ["30"]}),
        ("볼트 M8×1.25×30", "볼트", {T: ["8"], P: ["1.25"], L: ["30"]}),
        ("너트(M8)", "너트", {T: ["8"]}),
        ("와셔 평 M10.", "와셔평", {T: ["10"]}),
        ("육각렌치 5mm", "육각렌치", {L: ["5"]}),
        ("각파이프 30x30mm 6m", "각파이프", {L: ["30", "30", "6000"]}),
        ("시멘트 1.5kg", "시멘트", {W: ["1500"]}),
        ("파이프 1,000mm", "파이프", {L: ["1000"]}),
    ],
)
def test_specs(text: str, name: str, specs: dict[SpecKind, list[str]]) -> None:
    item = parse_item(text)
    assert item.name == name
    assert {kind: sorted(values.elements()) for kind, values in item.specs.items()} == {
        kind: sorted(map(Decimal, values)) for kind, values in specs.items()
    }
    assert not item.unknown


@pytest.mark.parametrize(
    ("text", "unknown"),
    [("볼트 SUS304", ["sus304"]), ("핸드타월 200매", ["200"]), ("레미콘 10m3", ["10m3"])],
)
def test_unknown_numbers_are_kept(text: str, unknown: list[str]) -> None:
    item = parse_item(text)
    assert (list(item.unknown), dict(item.specs)) == (unknown, {})


def test_spec_column_is_combined_and_counted_once() -> None:
    assert parse_item("볼트", "M8×30") == parse_item("볼트 M8×30")
    assert parse_item("볼트 M8×30", "M8×30") == parse_item("볼트 M8×30")


@pytest.mark.parametrize(
    ("left", "right", "relation"),
    [
        ("볼트 M8×30", "M8볼트 30mm", SpecRelation.SAME),
        ("볼트 M8×30", "볼트 M8×35", SpecRelation.CONFLICT),
        ("볼트 M8×30", "볼트 M10×30", SpecRelation.CONFLICT),
        ("볼트 M8×30", "볼트 M8", SpecRelation.UNSURE),
        ("볼트", "볼트 M8", SpecRelation.UNSURE),
        ("볼트 M8 SUS304", "볼트 M8 SUS316", SpecRelation.UNSURE),
        ("시멘트 1kg", "시멘트 1000g", SpecRelation.SAME),
        ("각재 30x30mm", "각재 30x40mm", SpecRelation.CONFLICT),
    ],
)
def test_compare(left: str, right: str, relation: SpecRelation) -> None:
    assert compare_specs(parse_item(left), parse_item(right)) is relation
    assert compare_specs(parse_item(right), parse_item(left)) is relation


def test_units() -> None:
    assert normalize_unit("EA") == normalize_unit("개") == normalize_unit(" pcs. ")
    assert normalize_unit("BOX") == normalize_unit("박스") != normalize_unit("개")
    assert normalize_unit(None) is None
    assert normalize_unit(" ") is None


@pytest.mark.parametrize(
    ("left", "right", "relation"),
    [
        ("세제 4L", "세제 4리터", SpecRelation.SAME),
        ("세제 4L", "세제 4000ml", SpecRelation.SAME),
        ("세제 500ml", "세제 500㎖", SpecRelation.SAME),
        ("세제 1.5L", "세제 1.5 ℓ", SpecRelation.SAME),
        ("봉투 50L", "봉투 100L", SpecRelation.CONFLICT),
        ("세제 4L", "세제 4kg", SpecRelation.UNSURE),
        ("세제 4L", "세제", SpecRelation.UNSURE),
        # 나사 길이 뒤의 L은 용량이 아니다
        ("볼트 M8×30L", "볼트 M8×30", SpecRelation.SAME),
        ("장갑 L", "장갑 M", SpecRelation.SAME),
    ],
)
def test_volume(left: str, right: str, relation: SpecRelation) -> None:
    assert compare_specs(parse_item(left), parse_item(right)) is relation
