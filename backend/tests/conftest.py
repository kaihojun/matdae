import json
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, Engine, create_engine, make_url, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.config import database_url

TEST_DATABASE = "matdae_test"

VISITOR = {"matdae_visitor": "A" * 43}
"""서버를 다시 켜도 같은 사람이 되도록 정해 둔 방문자 쿠키."""
SAMPLES = Path(__file__).resolve().parents[2] / "samples" / "check"


@pytest.fixture(autouse=True)
def no_real_api(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """실수로도 실제 AI나 Slack을 부르지 않도록 키와 주소를 지운다."""
    for name in (
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "ANTHROPIC_BASE_URL",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "EXTRACTION_MODEL",
        "AI_MODE",
        "UPLOAD_DIR",
        "DAILY_READS",
        "DAILY_VISITOR_READS",
        "DAILY_AI_USD",
        "DAILY_MEANINGS",
        "VISITOR_HEADER",
        "COOKIE_SECURE",
        "SLACK_WEBHOOK_URL",
        "PUBLIC_URL",
    ):
        monkeypatch.delenv(name, raising=False)
    yield


@pytest.fixture
def baseline_labels() -> dict[str, Any]:
    text = (SAMPLES / "baseline" / "labels.json").read_text(encoding="utf-8")
    labels: dict[str, Any] = json.loads(text)
    return labels


@pytest.fixture
def raw_order(baseline_labels: dict[str, Any]) -> dict[str, Any]:
    """직접 만든 가짜 AI 답. 실제 모델의 응답이 아니다."""
    order: dict[str, Any] = baseline_labels["documents"]["purchase_order.pdf"]
    return order


def migrate(connection: Connection, revision: str, down: bool = False) -> None:
    config = Config()
    migrations = Path(__file__).resolve().parents[1] / "app" / "db" / "migrations"
    config.set_main_option("script_location", str(migrations))
    config.attributes["connection"] = connection
    (command.downgrade if down else command.upgrade)(config, revision)


@pytest.fixture(scope="session")
def engine() -> Iterator[Engine]:
    """개발용 DB를 건드리지 않도록 같은 서버에 테스트용 DB를 따로 만들어 쓴다."""
    url = make_url(database_url())
    server = create_engine(url, isolation_level="AUTOCOMMIT", connect_args={"connect_timeout": 3})
    try:
        with server.connect() as connection:
            connection.execute(text(f"DROP DATABASE IF EXISTS {TEST_DATABASE} WITH (FORCE)"))
            connection.execute(text(f"CREATE DATABASE {TEST_DATABASE}"))
    except OperationalError:
        if os.environ.get("CI"):
            raise
        pytest.skip("DB가 꺼져 있습니다. docker compose up -d --wait로 켜 주세요")
    finally:
        server.dispose()
    test_engine = create_engine(url.set(database=TEST_DATABASE))
    with test_engine.connect() as connection:
        migrate(connection, "head")
    yield test_engine
    test_engine.dispose()


@pytest.fixture
def clean_engine(engine: Engine) -> Iterator[Engine]:
    """여러 세션이 실제로 커밋하는 API 테스트용. 앞뒤로 표를 비운다.

    다른 테스트가 넣은 값을 되돌려도 번호는 되돌아가지 않으므로 시작할 때도 비운다.
    """
    _empty(engine)
    yield engine
    _empty(engine)


def _empty(engine: Engine) -> None:
    with engine.begin() as connection:
        tables = "documents, reconciliations, usage_events, extraction_runs"
        connection.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))


@pytest.fixture
def db(engine: Engine) -> Iterator[Session]:
    """테스트가 끝나면 넣은 값을 모두 되돌린다."""
    with engine.connect() as connection:
        transaction = connection.begin()
        with Session(connection, join_transaction_mode="create_savepoint") as session:
            yield session
        transaction.rollback()
