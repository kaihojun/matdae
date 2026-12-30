"""품목명에서 규격을 떼어내고 표기를 통일한다. 원문은 바꾸지 않는다."""

import re
import unicodedata
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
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


class SpecRelation(StrEnum):
    SAME = "same"
    CONFLICT = "conflict"
    """같은 종류의 규격 값이 다르다. 연결하면 안 된다."""
    UNSURE = "unsure"
    """한쪽에만 규격이 있거나 해석하지 못한 숫자가 다르다. 사람이 봐야 한다."""


@dataclass(frozen=True)
class ParsedItem:
    name: str
    """규격, 공백, 기호를 뺀 이름."""
    specs: Mapping[SpecKind, Counter[Decimal]]
    unknown: Counter[str]
    """숫자가 들어 있지만 해석하지 못한 조각. 예: sus304, 200매의 200"""


_NUM = r"\d+(?:\.\d+)?"
_THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")
_THREAD = re.compile(
    rf"(?<![a-z0-9])m({_NUM})(?!\.?\d)"
    rf"(?:\s*x\s*({_NUM})(?!\.?\d))?(?:\s*x\s*({_NUM})(?!\.?\d))?(?:\s*(mm|cm)(?![a-z0-9]))?"
)
_LENGTH = re.compile(rf"(?<![a-z0-9.])((?:{_NUM}\s*x\s*)*{_NUM})\s*(mm|cm|m)(?![a-z0-9])")
_WEIGHT = re.compile(rf"(?<![a-z0-9.])({_NUM})\s*(kg|g)(?![a-z0-9])")
_VOLUME = re.compile(rf"(?<![a-z0-9.])({_NUM})\s*(?:(ml|l)(?![a-z0-9])|(리터)(?![가-힣]))")
_UNKNOWN = re.compile(r"[a-z0-9.]*\d[a-z0-9.]*")
_LONE_X = re.compile(r"(?<![^\W_])x(?![^\W_])")
_NOT_LETTER = re.compile(r"[\W_]+")
_MM = {"mm": Decimal(1), "cm": Decimal(10), "m": Decimal(1000)}
_ML = {"ml": Decimal(1), "l": Decimal(1000), "리터": Decimal(1000)}
_GRAM = {"g": Decimal(1), "kg": Decimal(1000)}


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower()
    text = re.sub(r"[×✕✖*]", "x", text)
    return _THOUSANDS.sub("", text)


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
        return " "

    def length(match: re.Match[str]) -> str:
        for value in re.findall(_NUM, match[1]):
            add(SpecKind.LENGTH, value, _MM[match[2]])
        return " "

    def weight(match: re.Match[str]) -> str:
        add(SpecKind.WEIGHT, match[1], _GRAM[match[2]])
        return " "

    def volume(match: re.Match[str]) -> str:
        add(SpecKind.VOLUME, match[1], _ML[match[2] or match[3]])
        return " "

    rest = _normalize(text)
    for pattern, handler in (
        (_THREAD, thread),
        (_LENGTH, length),
        (_WEIGHT, weight),
        (_VOLUME, volume),
    ):
        rest = pattern.sub(handler, rest)
    unknown = Counter(_UNKNOWN.findall(rest))
    rest = _LONE_X.sub(" ", _UNKNOWN.sub(" ", rest))
    return ParsedItem(_NOT_LETTER.sub("", rest), specs, unknown)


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
    )


def compare_specs(left: ParsedItem, right: ParsedItem) -> SpecRelation:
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
}


def normalize_unit(unit: str | None) -> str | None:
    if unit is None:
        return None
    cleaned = _NOT_LETTER.sub("", unicodedata.normalize("NFKC", unit).lower())
    return _UNIT_ALIASES.get(cleaned, cleaned) or None
