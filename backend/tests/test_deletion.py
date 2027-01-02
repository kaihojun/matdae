"""대조와 서류 삭제. 실제 PostgreSQL과 가짜 AI를 쓴다."""

from collections.abc import Callable, Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from builders import ORDER, STATEMENT, row
from conftest import VISITOR
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from test_api_documents import FakeClient, upload
from test_api_reconciliations import compared, ok, raw, result
from test_files import pdf

from app.config import AiMode, Limits, Settings
from app.llm.base import FatalLlmError, LlmClient
from app.llm.claude import DEFAULT_MODEL
from app.main import create_app
from app.services.meaning import Meaning

Start = Callable[..., TestClient]
SAME = [row("너트 M8")]
DIFFERENT = [row("너트 M8", "5")]
TABLES = ("documents", "document_lines", "reconciliations", "reconciliation_lines", "reviews")


@pytest.fixture
def start(clean_engine: Engine, tmp_path: Path) -> Iterator[Start]:
    opened: list[TestClient] = []

    def run(
        client: LlmClient, meaning: Meaning | None = None, limits: Limits | None = None
    ) -> TestClient:
        url = clean_engine.url.render_as_string(hide_password=False)
        settings = Settings(url, tmp_path / "uploads", AiMode.PRACTICE, limits)
        api = TestClient(create_app(settings, client, meaning), cookies=VISITOR)
        api.__enter__()
        opened.append(api)
        return api

    yield run
    for api in opened:
        api.__exit__(None, None, None)


def counts(engine: Engine) -> dict[str, Any]:
    with engine.connect() as connection:
        return {name: connection.scalar(text(f"SELECT count(*) FROM {name}")) for name in TABLES}


def set_status(engine: Engine, table: str, status: str) -> None:
    with engine.begin() as connection:
        connection.execute(text(f"UPDATE {table} SET status = :status"), {"status": status})


def files(folder: Path) -> int:
    return len(list((folder / "uploads").glob("*.pdf")))


def test_delete_comparison_then_documents(
    start: Start, clean_engine: Engine, tmp_path: Path
) -> None:
    api, found = compared(start, SAME, DIFFERENT)
    line = found["lines"][0]
    path = f"/api/document-lines/{line['statement_line']['id']}"
    ok(
        api.patch(path, json={"quantity": "4", "amount": "400", "reason": "오타"})
    )  # 지난 결과도 남긴다
    line_id = result(api)["lines"][0]["id"]
    ok(api.post(f"/api/reconciliation-lines/{line_id}/reviews", json={"action": "APPROVE"}))
    assert counts(clean_engine)["reviews"] >= 2

    refused = ok(api.delete("/api/documents/1"), 409)
    assert "대조를 먼저" in refused["detail"] and files(tmp_path) == 2

    assert api.delete("/api/reconciliations/1").status_code == 204
    ok(api.get("/api/reconciliations/1"), 404)
    left = counts(clean_engine)
    assert (left["reconciliations"], left["reconciliation_lines"], left["reviews"]) == (0, 0, 0)
    unused = ok(api.get("/api/documents?unused=true"))
    assert [item["id"] for item in unused] == [2, 1] and files(tmp_path) == 2

    for number in (1, 2):
        assert api.delete(f"/api/documents/{number}").status_code == 204
        ok(api.get(f"/api/documents/{number}"), 404)
    assert set(counts(clean_engine).values()) == {0} and files(tmp_path) == 0
    with clean_engine.connect() as connection:
        runs = connection.execute(
            text("SELECT document_id, response, input_tokens FROM extraction_runs")
        ).all()
    # 서류의 내용은 지우고 쓴 양만 남긴다
    assert [tuple(run) for run in runs] == [(None, None, 10)] * 2


def test_documents_can_be_compared_again(start: Start) -> None:
    api, _ = compared(start, SAME, DIFFERENT)
    assert api.delete("/api/reconciliations/1").status_code == 204
    ok(api.post("/api/reconciliations", json={"order_id": 1, "statement_id": 2}), 202)
    assert result(api, 2)["status"] == "NEEDS_REVIEW"


def test_other_comparison_stays(start: Start) -> None:
    client = FakeClient(raw(ORDER, SAME), raw(STATEMENT, SAME), raw(STATEMENT, DIFFERENT))
    api = start(client)
    upload(api, pdf())
    for number in (2, 3):
        upload(api, pdf(), doc_type=STATEMENT)
        ok(api.post("/api/reconciliations", json={"order_id": 1, "statement_id": number}), 202)
    before = result(api, 2)
    assert api.delete("/api/reconciliations/1").status_code == 204
    assert result(api, 2) == before
    ok(api.delete("/api/documents/1"), 409)
    assert api.delete("/api/documents/2").status_code == 204


def test_waiting_and_completed_can_be_deleted(start: Start, clean_engine: Engine) -> None:
    api = start(FakeClient(raw(ORDER, SAME), raw(STATEMENT, SAME)))
    upload(api, pdf())
    ok(api.post("/api/reconciliations", json={"order_id": 1}), 202)
    assert api.delete("/api/reconciliations/1").status_code == 204
    upload(api, pdf(), doc_type=STATEMENT)
    ok(api.post("/api/reconciliations", json={"order_id": 1, "statement_id": 2}), 202)
    assert ok(api.post("/api/reconciliations/2/complete"))["status"] == "COMPLETED"
    assert api.delete("/api/reconciliations/2").status_code == 204
    assert counts(clean_engine)["reconciliations"] == 0


def test_cannot_delete_while_working(start: Start, clean_engine: Engine, tmp_path: Path) -> None:
    api, _ = compared(start, SAME, DIFFERENT)
    before = counts(clean_engine)
    set_status(clean_engine, "reconciliations", "PROCESSING")
    ok(api.delete("/api/reconciliations/1"), 409)
    assert counts(clean_engine) == before
    set_status(clean_engine, "reconciliations", "FAILED")
    assert api.delete("/api/reconciliations/1").status_code == 204
    set_status(clean_engine, "documents", "PROCESSING")
    ok(api.delete("/api/documents/1"), 409)
    assert files(tmp_path) == 2


def test_missing_file_does_not_stop_deletion(start: Start, tmp_path: Path) -> None:
    api = start(FakeClient(FatalLlmError("가짜 오류")))
    upload(api, pdf())
    for file in (tmp_path / "uploads").iterdir():
        file.unlink()
    assert api.delete("/api/documents/1").status_code == 204
    assert ok(api.get("/api/documents")) == []


def test_deleting_does_not_give_back_daily_limit(start: Start, clean_engine: Engine) -> None:
    client = FakeClient(raw(ORDER, SAME), raw(ORDER, SAME))
    client.model = DEFAULT_MODEL
    api = start(client, Meaning(None), Limits(reads=9, visitor_reads=9, cost=Decimal("0.05")))
    assert upload(api, pdf()).status_code == 202
    with clean_engine.begin() as connection:
        connection.execute(text("UPDATE extraction_runs SET input_tokens = 400000"))  # $0.04
    assert api.delete("/api/documents/1").status_code == 204
    refused = upload(api, pdf())
    assert refused.status_code == 429 and "AI 요금" in refused.json()["detail"]
