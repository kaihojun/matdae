"""Slack 알림. 로컬 가짜 서버로 보내며 실제 Slack으로는 나가지 않는다."""

import logging
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest
from builders import ORDER, STATEMENT, row
from conftest import VISITOR
from fake_server import FakeServer, serve
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from test_api_documents import FakeClient, upload
from test_api_reconciliations import compared, ok, raw, result
from test_files import pdf

from app.config import AiMode, Settings, load_settings
from app.llm.base import LlmClient, TransientLlmError
from app.llm.embeddings import Vector
from app.main import create_app
from app.services import reconciliation
from app.services.meaning import Meaning
from app.services.slack import Slack, SlackError

SECRET = "T000/B000/secret"
Start = Callable[..., TestClient]
SAME = [row("너트 M8")]
DIFFERENT = [row("너트 M8", "5")]


@pytest.fixture
def server() -> Iterator[FakeServer]:
    with serve({}) as fake:
        yield fake


@pytest.fixture
def start(clean_engine: Engine, tmp_path: Path, server: FakeServer) -> Iterator[Start]:
    opened: list[TestClient] = []

    def run(
        client: LlmClient | None = None, meaning: Meaning | None = None, url: str | None = None
    ) -> TestClient:
        settings = Settings(
            clean_engine.url.render_as_string(hide_password=False),
            tmp_path / "uploads",
            AiMode.PRACTICE,
            slack_webhook_url=f"{url or server.url}/{SECRET}",
            public_url="https://matdae.test",
        )
        api = TestClient(create_app(settings, client, meaning), cookies=VISITOR)
        api.__enter__()
        opened.append(api)
        return api

    yield run
    for api in opened:
        api.__exit__(None, None, None)


def notified(engine: Engine) -> bool:
    with engine.connect() as connection:
        return connection.scalar(text("SELECT notified_at FROM reconciliations")) is not None


def test_notifies_only_number_and_count(
    start: Start, clean_engine: Engine, server: FakeServer
) -> None:
    order = [row("너트 M8"), row("볼트 M6"), row("와셔 M8")]
    _, found = compared(start, order, [row("너트 M8", "5"), row("볼트 M6")])
    assert found["status"] == "NEEDS_REVIEW" and found["remaining"] == 2
    # 서류의 내용은 들어가지 않는다
    assert server.requests == [
        {
            "text": "*확인이 필요한 대조가 있습니다 (대조 1)*\n확인할 항목 2개\n"
            "<https://matdae.test/reconciliations/1|결과 보기>"
        }
    ]
    assert notified(clean_engine)


def test_matched_is_not_notified(start: Start, clean_engine: Engine, server: FakeServer) -> None:
    _, found = compared(start, SAME, SAME)
    assert found["status"] == "MATCHED"
    assert server.requests == [] and not notified(clean_engine)


def test_failed_comparison_is_not_notified(
    start: Start, server: FakeServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: Any, **__: Any) -> None:
        raise RuntimeError

    with monkeypatch.context() as patch:
        patch.setattr(reconciliation, "compare", broken)
        api, found = compared(start, SAME, DIFFERENT)
    assert found["status"] == "FAILED" and server.requests == []
    # 다시 비교해 확인할 항목이 나오면 그때 알린다
    ok(api.post("/api/reconciliations/1/retry"), 202)
    assert result(api)["status"] == "NEEDS_REVIEW" and len(server.requests) == 1


def retryable() -> Meaning:
    """임베딩이 늘 실패해 여러 번 다시 비교할 수 있다."""

    def embed(_: Sequence[str]) -> list[Vector]:
        raise TransientLlmError("가짜 오류")

    return Meaning(embed)


@pytest.mark.parametrize("status", [403, 404, 429, 500])
def test_failure_keeps_result_and_is_sent_later(
    start: Start,
    clean_engine: Engine,
    server: FakeServer,
    caplog: pytest.LogCaptureFixture,
    status: int,
) -> None:
    server.status = status
    api, found = compared(start, [row("드릴비트 6mm")], [row("기리 6mm")], retryable())
    assert (found["status"], found["remaining"], found["error"]) == ("NEEDS_REVIEW", 2, None)
    assert len(server.requests) == 1 and not notified(clean_engine)
    assert f"HTTP {status}" in caplog.text and "secret" not in caplog.text

    server.status = 200
    for _ in range(2):  # 보낸 뒤에는 다시 비교해도 또 알리지 않는다
        ok(api.post("/api/reconciliations/1/retry"), 202)
    assert len(server.requests) == 2 and notified(clean_engine)


def test_edit_is_not_notified(start: Start, server: FakeServer) -> None:
    api, found = compared(start, SAME, SAME)
    line_id = found["lines"][0]["statement_line"]["id"]
    ok(api.patch(f"/api/document-lines/{line_id}", json={"quantity": "5", "amount": "500"}))
    assert result(api)["status"] == "NEEDS_REVIEW" and server.requests == []


def test_waiting_order_is_not_notified(start: Start, server: FakeServer) -> None:
    api = start(FakeClient(raw(ORDER, SAME), raw(STATEMENT, DIFFERENT)))
    upload(api, pdf())
    ok(api.post("/api/reconciliations", json={"order_id": 1}), 202)
    assert server.requests == []
    upload(api, pdf(), doc_type=STATEMENT)
    ok(api.post("/api/reconciliations", json={"order_id": 1, "statement_id": 2}), 202)
    assert len(server.requests) == 1


def test_unreachable_and_unexpected_error(
    start: Start,
    clean_engine: Engine,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with serve({}) as closed:
        url = closed.url
    api, found = compared(
        lambda client, meaning: start(client, meaning, url),
        [row("드릴비트 6mm")],
        [row("기리 6mm")],
        retryable(),
    )
    assert found["status"] == "NEEDS_REVIEW" and "연결하지 못했습니다" in caplog.text

    def broken(self: Slack, *_: int) -> None:
        raise RuntimeError(self.webhook_url)

    monkeypatch.setattr(Slack, "notify", broken)
    ok(api.post("/api/reconciliations/1/retry"), 202)
    assert result(api)["status"] == "NEEDS_REVIEW" and not notified(clean_engine)
    assert "RuntimeError" in caplog.text and "secret" not in caplog.text


def test_timeout(server: FakeServer) -> None:
    server.delay = 1.0
    with pytest.raises(SlackError, match="연결하지 못했습니다") as caught:
        Slack(f"{server.url}/{SECRET}", "https://matdae.test", timeout=0.2).notify(1, 1)
    assert "secret" not in str(caught.value) and len(server.requests) == 1


def test_settings(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    plain = load_settings()
    assert (plain.slack_webhook_url, plain.public_url) == (None, "http://localhost:3000")
    url = f"https://hooks.slack.com/services/{SECRET}"
    monkeypatch.setenv("SLACK_WEBHOOK_URL", url)
    monkeypatch.setenv("PUBLIC_URL", "https://matdae.test/")
    settings = load_settings()
    assert (settings.slack_webhook_url, settings.public_url) == (url, "https://matdae.test")
    assert "secret" not in repr(settings) + repr(Slack(url, settings.public_url))
    for wrong in (
        f"http://hooks.slack.com/{SECRET}",
        f"https://hooks.slack.com.evil.test/{SECRET}",
    ):
        monkeypatch.setenv("SLACK_WEBHOOK_URL", wrong)
        with pytest.raises(ValueError, match="SLACK_WEBHOOK_URL") as caught:
            load_settings()
        assert "secret" not in str(caught.value)
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "")
    monkeypatch.setenv("PUBLIC_URL", "https://matdae.test|나쁜 글>")
    with pytest.raises(ValueError, match="PUBLIC_URL"):
        load_settings()
