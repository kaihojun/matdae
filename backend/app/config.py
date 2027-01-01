"""환경변수로 바꿀 수 있는 설정."""

import os
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATABASE_URL = "postgresql+psycopg://matdae:matdae@127.0.0.1:5432/matdae"
"""compose.yaml의 개발용 DB."""


class AiMode(StrEnum):
    PRACTICE = "practice"
    """샘플의 저장된 응답을 쓴다. AI를 호출하지 않아 비용이 없다."""
    LIVE = "live"


@dataclass(frozen=True)
class Limits:
    """실제 AI를 쓸 때의 하루 한도."""

    reads: int = 40
    """모두 합쳐 읽는 서류 수."""
    visitor_reads: int = 10
    """한 사람이 읽는 서류 수."""
    cost: Decimal = Decimal("0.10")
    """서류 읽기에 쓰는 달러."""
    meanings: int = 100
    """품목명을 임베딩으로 견주는 횟수."""


@dataclass(frozen=True)
class Settings:
    database_url: str
    upload_dir: Path
    ai_mode: AiMode
    limits: Limits | None = None
    """없으면 세지 않는다. 연습 모드는 비용이 없어 세지 않는다."""
    visitor_header: str | None = None
    """방문자의 주소가 적힌 헤더. 바깥의 값을 덮어쓰는 서버 뒤에서만 정한다."""
    cookie_secure: bool = False
    """방문자 쿠키를 HTTPS에서만 쓴다. 공개 서버에서는 반드시 켠다."""


def database_url() -> str:
    return os.environ.get("DATABASE_URL") or DEFAULT_DATABASE_URL


def _limit(name: str, default: Decimal) -> Decimal:
    value = os.environ.get(name)
    try:
        number = Decimal(value) if value else default
    except InvalidOperation:
        number = Decimal(-1)
    if not number.is_finite() or number < 0:
        raise ValueError(f"{name}는 0 이상의 숫자여야 합니다: {value}")
    return number


def _count(name: str, default: int) -> int:
    number = _limit(name, Decimal(default))
    if number != int(number):
        raise ValueError(f"{name}는 정수여야 합니다: {number}")
    return int(number)


def load_limits() -> Limits:
    return Limits(
        reads=_count("DAILY_READS", Limits.reads),
        visitor_reads=_count("DAILY_VISITOR_READS", Limits.visitor_reads),
        cost=_limit("DAILY_AI_USD", Limits.cost),
        meanings=_count("DAILY_MEANINGS", Limits.meanings),
    )


def _flag(name: str) -> bool:
    value = os.environ.get(name) or "false"
    if value not in ("true", "false"):
        raise ValueError(f"{name}는 true나 false여야 합니다: {value}")
    return value == "true"


def load_settings() -> Settings:
    """실수로 비용이 들지 않도록 AI_MODE를 정하지 않으면 연습 모드로 켠다."""
    mode = os.environ.get("AI_MODE") or AiMode.PRACTICE
    if mode not in list(AiMode):
        raise ValueError(f"AI_MODE는 practice나 live여야 합니다: {mode}")
    return Settings(
        database_url=database_url(),
        upload_dir=Path(os.environ.get("UPLOAD_DIR") or ROOT / "uploads"),
        ai_mode=AiMode(mode),
        limits=load_limits() if mode == AiMode.LIVE else None,
        visitor_header=os.environ.get("VISITOR_HEADER") or None,
        cookie_secure=_flag("COOKIE_SECURE"),
    )
