"""품목명에서 규격을 떼어내고 표기를 통일한다. 원문은 바꾸지 않는다."""

import re
import unicodedata
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, replace
from decimal import Decimal
from enum import StrEnum


class SpecKind(StrEnum):
    THREAD = "thread"
    """나사 굵기. M8"""
    PITCH = "pitch"
    """나사 간격(mm). M8×1.25×30의 1.25"""
    LENGTH = "length"
    """길이(mm)"""
    WEIGHT = "weight"
    """무게(g)"""
    VOLUME = "volume"
    """용량(ml)"""
    SIZE = "size"
    """S, M, L 사이즈. 작은 것부터 매긴 순서"""


class SpecRelation(StrEnum):
    SAME = "same"
    CONFLICT = "conflict"
    """같은 종류의 규격 값이 다르다. 연결하면 안 된다."""
    UNSURE = "unsure"
    """한쪽에만 규격이 있거나 해석하지 못한 숫자가 다르다. 사람이 봐야 한다."""


@dataclass(frozen=True)
class ParsedItem:
    name: str
    """숫자 규격, 공백, 기호를 뺀 이름. 사이즈 글자는 남긴다."""
    specs: Mapping[SpecKind, Counter[Decimal]]
    unknown: Counter[str]
    """숫자가 들어 있지만 해석하지 못한 조각. 예: sus304, 200매의 200"""
    korean_size: Decimal | None = None
    """대, 중, 소. 락스(대)처럼 규격이 아닐 수도 있어 상대가 사이즈를 적었을 때만 쓴다."""


_NUM = r"\d+(?:\.\d+)?"
_THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")
_THREAD = re.compile(
    rf"(?<![a-z0-9])m({_NUM})(?!\.?\d)"
    rf"(?:\s*x\s*({_NUM})(?!\.?\d))?(?:\s*x\s*({_NUM})(?!\.?\d))?(?:\s*(mm|cm)(?![a-z0-9]))?"
)
# 90cm×100m처럼 숫자마다 단위가 다를 수 있다
_LENGTH = re.compile(
    rf"(?<![a-z0-9.])(?:{_NUM}\s*(?:mm|cm|m)?\s*x\s*)*{_NUM}\s*(?:mm|cm|m)(?![a-z0-9])"
)
_LENGTH_PART = re.compile(rf"({_NUM})\s*(mm|cm|m)?")
_BARE_SIZE = re.compile(rf"{_NUM}(?:x{_NUM})+")
"""단위 없는 가로×세로. 4x16"""
_MILLI = re.compile(r"(?<=\d)\s*미리(?![가-힣])")
_DIAMETER = re.compile(
    rf"[φø⌀∅]\s*({_NUM})(?!\.?\d)(?:\s*(mm|cm)(?![a-z0-9]))?|(?<![a-z0-9.])({_NUM})\s*[φø⌀∅]"
)
# M12-100, M6 L20. M8-1.25(나사 간격)와 M10-10.9(강도)는 길이가 아니다
_THREAD_LENGTH = re.compile(
    rf"(?<![a-z0-9])(m{_NUM})\s*(?:-\s*(\d{{2,}})|x?\s*l\s*(\d+))(?!\.?\d|\s*x)"
)
_WEIGHT = re.compile(rf"(?<![a-z0-9.])({_NUM})\s*(kg|g)(?![a-z0-9])")
_VOLUME = re.compile(rf"(?<![a-z0-9.])({_NUM})\s*(?:(ml|l)(?![a-z0-9])|(리터)(?![가-힣]))")
_DONE = "\0"
"""이미 읽은 규격이 있던 자리. M8×30L의 L을 사이즈로 읽지 않게 한다."""
# L자, M형처럼 모양을 뜻하는 글자는 사이즈가 아니다
_SIZE = re.compile(rf"(?<![a-z0-9{_DONE}])(xs|s|m|l|xl|xxl|2xl|3xl)(?![a-z0-9]|(?!사이즈)[가-힣])")
_SIZES = {
    size: Decimal(order)
    for order, sizes in enumerate(
        (("xs",), ("s",), ("m",), ("l",), ("xl",), ("xxl", "2xl"), ("3xl",))
    )
    for size in sizes
}
_KOREAN_SIZE = re.compile(r"(?<![^\W_])(대|중|소)(?![^\W_])")
_KOREAN_SIZES = {"대": _SIZES["l"], "중": _SIZES["m"], "소": _SIZES["s"]}
_UNKNOWN = re.compile(r"[a-z0-9.]*\d[a-z0-9.]*")
_LONE_X = re.compile(r"(?<![^\W_])x(?![^\W_])")
_NOT_LETTER = re.compile(r"[\W_]+")
_MM = {"mm": Decimal(1), "cm": Decimal(10), "m": Decimal(1000)}
_ML = {"ml": Decimal(1), "l": Decimal(1000), "리터": Decimal(1000)}
_GRAM = {"g": Decimal(1), "kg": Decimal(1000)}


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower()
    text = re.sub(r"[×✕✖*]", "x", text)
    text = _THOUSANDS.sub("", text)
    text = re.sub(r"(?<=\d)\s*x\s*(?=\d)", "x", text)
    text = _MILLI.sub("mm", text)
    # 단위 없는 지름은 mm로 본다. Φ25는 25mm다
    text = _DIAMETER.sub(lambda m: f" {m[1] or m[3]}{m[2] or 'mm'}", text)
    return _THREAD_LENGTH.sub(lambda m: f"{m[1]}x{m[2] or m[3]}", text)


def _parse(text: str) -> ParsedItem:
    specs: dict[SpecKind, Counter[Decimal]] = {}

    def add(kind: SpecKind, value: str, scale: Decimal = Decimal(1)) -> None:
        specs.setdefault(kind, Counter())[Decimal(value) * scale] += 1

    def thread(match: re.Match[str]) -> str:
        size, second, third, unit = match.groups()
        add(SpecKind.THREAD, size)
        length = third or second
        if third:
            add(SpecKind.PITCH, second)
        if length:
            # 단위가 없으면 mm로 본다. M8×30은 길이 30mm다
            add(SpecKind.LENGTH, length, _MM[unit or "mm"])
        return _DONE

    def length(match: re.Match[str]) -> str:
        # 단위가 없는 숫자는 바로 뒤 숫자의 단위를 따른다. 30x30mm는 둘 다 mm다
        unit = ""
        for value, own_unit in reversed(_LENGTH_PART.findall(match[0])):
            unit = own_unit or unit
            add(SpecKind.LENGTH, value, _MM[unit])
        return _DONE

    def weight(match: re.Match[str]) -> str:
        add(SpecKind.WEIGHT, match[1], _GRAM[match[2]])
        return _DONE

    def volume(match: re.Match[str]) -> str:
        add(SpecKind.VOLUME, match[1], _ML[match[2] or match[3]])
        return _DONE

    rest = _normalize(text)
    for pattern, handler in (
        (_THREAD, thread),
        (_LENGTH, length),
        (_WEIGHT, weight),
        (_VOLUME, volume),
    ):
        rest = pattern.sub(handler, rest)
    for match in _SIZE.finditer(rest):
        specs.setdefault(SpecKind.SIZE, Counter())[_SIZES[match[1]]] += 1
    korean = _KOREAN_SIZE.search(rest)
    unknown = Counter(text for text in _UNKNOWN.findall(rest) if text not in _SIZES)
    rest = _LONE_X.sub(" ", _UNKNOWN.sub(" ", rest))
    return ParsedItem(
        _NOT_LETTER.sub("", rest), specs, unknown, _KOREAN_SIZES[korean[1]] if korean else None
    )


def parse_item(item_name: str | None, spec: str | None = None) -> ParsedItem:
    """품목명과 규격 열을 함께 읽는다. 양쪽에 같은 규격이 적혀 있으면 한 번만 센다."""
    name, column = _parse(item_name or ""), _parse(spec or "")
    kinds = name.specs.keys() | column.specs.keys()
    return ParsedItem(
        name=name.name + column.name,
        specs={
            kind: name.specs.get(kind, Counter()) | column.specs.get(kind, Counter())
            for kind in kinds
        },
        unknown=name.unknown | column.unknown,
        korean_size=column.korean_size or name.korean_size,
    )


def _with_unit_of(item: ParsedItem, other: ParsedItem) -> ParsedItem:
    """단위 없는 가로×세로를 mm나 cm로 봐서 상대와 숫자가 맞을 때만 길이로 읽는다."""
    lengths = other.specs.get(SpecKind.LENGTH)
    if lengths is None or SpecKind.LENGTH in item.specs:
        return item
    for text in item.unknown:
        if not _BARE_SIZE.fullmatch(text):
            continue
        for unit in ("mm", "cm"):
            if Counter(Decimal(value) * _MM[unit] for value in text.split("x")) == lengths:
                specs = {**item.specs, SpecKind.LENGTH: lengths}
                return replace(item, specs=specs, unknown=item.unknown - Counter([text]))
    return item


def _with_size(item: ParsedItem, other: ParsedItem) -> ParsedItem:
    """상대가 사이즈를 적었으면 대, 중, 소를 L, M, S로 읽는다."""
    if item.korean_size is None or SpecKind.SIZE in item.specs:
        return item
    if SpecKind.SIZE not in other.specs and other.korean_size is None:
        return item
    return replace(item, specs={**item.specs, SpecKind.SIZE: Counter([item.korean_size])})


def compare_specs(left: ParsedItem, right: ParsedItem) -> SpecRelation:
    left, right = _with_unit_of(left, right), _with_unit_of(right, left)
    left, right = _with_size(left, right), _with_size(right, left)
    shared = left.specs.keys() & right.specs.keys()
    if any(left.specs[kind] != right.specs[kind] for kind in shared):
        return SpecRelation.CONFLICT
    if left.specs.keys() != right.specs.keys() or left.unknown != right.unknown:
        return SpecRelation.UNSURE
    return SpecRelation.SAME


_UNIT_ALIASES = {
    "ea": "개",
    "pc": "개",
    "pcs": "개",
    "box": "박스",
    "bx": "박스",
    "set": "세트",
    "roll": "롤",
    "봉지": "봉",
}


def normalize_unit(unit: str | None) -> str | None:
    if unit is None:
        return None
    cleaned = _NOT_LETTER.sub("", unicodedata.normalize("NFKC", unit).lower())
    return _UNIT_ALIASES.get(cleaned, cleaned) or None
