"""환경변수로 바꿀 수 있는 설정."""

import os

DEFAULT_DATABASE_URL = "postgresql+psycopg://matdae:matdae@127.0.0.1:5432/matdae"
"""compose.yaml의 개발용 DB."""


def database_url() -> str:
    return os.environ.get("DATABASE_URL") or DEFAULT_DATABASE_URL
