"""환경변수로 바꿀 수 있는 설정."""

import os
from dataclasses import dataclass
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
class Settings:
    database_url: str
    upload_dir: Path
    ai_mode: AiMode


def database_url() -> str:
    return os.environ.get("DATABASE_URL") or DEFAULT_DATABASE_URL


def load_settings() -> Settings:
    """실수로 비용이 들지 않도록 AI_MODE를 정하지 않으면 연습 모드로 켠다."""
    mode = os.environ.get("AI_MODE") or AiMode.PRACTICE
    if mode not in list(AiMode):
        raise ValueError(f"AI_MODE는 practice나 live여야 합니다: {mode}")
    return Settings(
        database_url=database_url(),
        upload_dir=Path(os.environ.get("UPLOAD_DIR") or ROOT / "uploads"),
        ai_mode=AiMode(mode),
    )
