"""문서에 적힌 숫자 글자를 Decimal로 바꾼다."""

import re
from decimal import Decimal

_NUMBER = re.compile(r"-?(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?")


class NumberFormatError(ValueError):
    """숫자로 읽을 수 없는 값."""


def parse_decimal(text: str | None) -> Decimal | None:
    """빈 값은 None으로 두고, 숫자로 확신할 수 없으면 추측하지 않고 오류를 낸다."""
    if text is None or not text.strip():
        return None
    cleaned = text.strip().removeprefix("₩").removesuffix("원").strip()
    if not _NUMBER.fullmatch(cleaned):
        raise NumberFormatError(f"숫자로 읽을 수 없습니다: {text!r}")
    return Decimal(cleaned.replace(",", ""))
