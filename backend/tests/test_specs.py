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
    ],
)
def test_volume(left: str, right: str, relation: SpecRelation) -> None:
    assert compare_specs(parse_item(left), parse_item(right)) is relation


@pytest.mark.parametrize(
    ("left", "right", "relation"),
    [
        # 숫자마다 단위가 붙은 규격
        ("종이 90cm×100m", "종이 900mm×100m", SpecRelation.SAME),
        ("종이 90cm×100m", "종이 90cm×50m", SpecRelation.CONFLICT),
        ("종이 90cm×100m", "종이 90mm×100m", SpecRelation.CONFLICT),
        ("테이프 19mm × 10m", "테이프 1.9cm*10m", SpecRelation.SAME),
        # 미리
        ("렌치 5mm", "렌치 5미리", SpecRelation.SAME),
        ("렌치 5mm", "렌치 6 미리", SpecRelation.CONFLICT),
        ("세제 500ml", "세제 500미리", SpecRelation.UNSURE),
        # 지름 기호
        ("밴드 25mm", "밴드 Φ25", SpecRelation.SAME),
        ("밴드 25mm", "밴드 ø 25mm", SpecRelation.SAME),
        ("밴드 25mm", "밴드 25φ", SpecRelation.SAME),
        ("밴드 25mm", "밴드 Φ30", SpecRelation.CONFLICT),
        ("파이프 25mm×3m", "파이프 Φ25×3m", SpecRelation.SAME),
        # 나사 길이
        ("볼트 M12×100", "볼트 M12-100", SpecRelation.SAME),
        ("볼트 M6×20", "볼트 M6 L20", SpecRelation.SAME),
        ("볼트 M12×100", "볼트 M12-120", SpecRelation.CONFLICT),
        ("볼트 M8×30", "볼트 M8-1.25", SpecRelation.UNSURE),
        ("볼트 M10×10", "볼트 M10-10.9", SpecRelation.UNSURE),
        # 한쪽에 단위가 없는 가로×세로. 맞지 않으면 다르다고 단정하지 않는다
        ("피스 4×16mm", "피스 4×16", SpecRelation.SAME),
        ("커버 110×110cm", "커버 1100×1100", SpecRelation.SAME),
        ("봉투 20×30cm", "봉투 20 x 30", SpecRelation.SAME),
        ("봉투 20×30cm", "봉투 20×40", SpecRelation.UNSURE),
        ("테이프 19mm×10m", "테이프 19×10", SpecRelation.UNSURE),
        ("커버 110×110cm", "커버 110", SpecRelation.UNSURE),
        ("커버 110×110", "커버 1100×1100", SpecRelation.UNSURE),
    ],
)
def test_notations(left: str, right: str, relation: SpecRelation) -> None:
    assert compare_specs(parse_item(left), parse_item(right)) is relation
    assert compare_specs(parse_item(right), parse_item(left)) is relation


def test_notation_is_not_left_in_the_name() -> None:
    assert parse_item("육각 렌치 5미리").name == "육각렌치"
    assert parse_item("밴드(호스용) Φ25").name == "밴드호스용"


def test_roll_and_bag_units() -> None:
    assert normalize_unit("ROLL") == normalize_unit("롤") != normalize_unit("봉")
    assert normalize_unit("봉지") == normalize_unit("봉") != normalize_unit("박스")


@pytest.mark.parametrize(
    ("left", "right", "relation"),
    [
        ("니트릴장갑 L", "장갑(니트릴) L", SpecRelation.SAME),
        ("니트릴장갑 L", "니트릴장갑(l)", SpecRelation.SAME),
        ("니트릴장갑L", "니트릴장갑 L사이즈", SpecRelation.SAME),
        ("작업복 XXL", "작업복 2XL", SpecRelation.SAME),
        ("니트릴장갑 L", "니트릴 장갑 M", SpecRelation.CONFLICT),
        ("작업복 L", "작업복 XL", SpecRelation.CONFLICT),
        # 한쪽에만 있으면 사람이 확인한다
        ("니트릴장갑 L", "니트릴장갑", SpecRelation.UNSURE),
        ("니트릴장갑 L 100매", "니트릴장갑 M 100매", SpecRelation.CONFLICT),
        ("라텍스장갑 L", "장갑(라텍스) 대", SpecRelation.SAME),
        ("라텍스장갑 M", "장갑(라텍스) 대", SpecRelation.CONFLICT),
        ("락스(대) 4L", "락스(소) 4L", SpecRelation.CONFLICT),
        # 상대가 사이즈를 적지 않았으면 대는 이름의 일부로 둔다
        ("락스 4L", "락스(대) 4리터", SpecRelation.SAME),
        ("대봉투 L", "중봉투 L", SpecRelation.SAME),
        # 용량, 길이, 나사, 모양을 뜻하는 글자는 사이즈가 아니다
        ("락스 4 L", "락스 4리터", SpecRelation.SAME),
        ("화장지 300 M", "화장지 300m", SpecRelation.SAME),
        ("볼트 M8×30L", "볼트 M8×30", SpecRelation.SAME),
        ("L자 브라켓", "브라켓(L형)", SpecRelation.SAME),
    ],
)
def test_sizes(left: str, right: str, relation: SpecRelation) -> None:
    assert compare_specs(parse_item(left), parse_item(right)) is relation
    assert compare_specs(parse_item(right), parse_item(left)) is relation


def test_size_in_spec_column_is_counted_once() -> None:
    assert parse_item("장갑 L", "L").specs == parse_item("장갑", "L").specs
