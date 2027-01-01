"""서류 업로드부터 읽기까지. 실제 PostgreSQL과 가짜 AI를 쓴다.

TestClient는 백그라운드 작업이 끝난 뒤 돌아오므로 바로 결과를 볼 수 있다.
"""

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from conftest import SAMPLES, VISITOR
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, text
from sqlalchemy.orm import Session
from test_files import pdf
from test_photos import GPS, photo

from app.config import AiMode, Settings, load_settings
from app.db.models import Document, DocumentStatus, ExtractionRun
from app.llm.base import PDF, FatalLlmError, LlmClient, LlmResponse, Usage
from app.main import create_app, create_client

ORDER = SAMPLES / "baseline" / "purchase_order.pdf"


class FakeClient:
    """정해 둔 결과를 차례로 돌려준다."""

    model = "fake"

    def __init__(self, *outcomes: Any) -> None:
        self.outcomes = list(outcomes)
        self.received: list[tuple[bytes, str]] = []

    def generate(self, data: bytes, media_type: str = PDF) -> LlmResponse:
        self.received.append((data, media_type))
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return LlmResponse(json.dumps(outcome), True, Usage(10, 20), {"id": "fake"})


Start = Callable[..., TestClient]


@pytest.fixture
def start(clean_engine: Engine, tmp_path: Path) -> Iterator[Start]:
    opened: list[TestClient] = []

    def run(client: LlmClient | None = None) -> TestClient:
        url = clean_engine.url.render_as_string(hide_password=False)
        settings = Settings(url, tmp_path / "uploads", AiMode.PRACTICE)
        api = TestClient(create_app(settings, client), cookies=VISITOR)
        api.__enter__()
        opened.append(api)
        return api

    yield run
    for api in opened:
        api.__exit__(None, None, None)


def upload(
    api: TestClient, data: bytes, name: str = "발주서.pdf", doc_type: str = "purchase_order"
) -> Any:
    return api.post("/api/documents", data={"doc_type": doc_type}, files={"file": (name, data)})


def test_practice_mode_reads_sample(start: Start, tmp_path: Path) -> None:
    api = start()
    assert api.get("/api/health").json() == {"ai_mode": "practice"}
    response = upload(api, ORDER.read_bytes(), "C:\\서류\\../발주서.pdf")
    assert response.status_code == 202
    created = response.json()
    assert (created["status"], created["original_name"]) == ("PROCESSING", "발주서.pdf")
    assert "stored_name" not in created

    done = api.get(f"/api/documents/{created['id']}").json()
    assert (done["status"], done["error"]) == ("EXTRACTED", None)
    labels = json.loads((ORDER.parent / "labels.json").read_text(encoding="utf-8"))
    expected = labels["documents"][ORDER.name]
    assert [line["item_name"] for line in done["lines"]] == [
        line["item_name"] for line in expected["lines"]
    ]
    assert [line["position"] for line in done["lines"]] == [1, 2, 3, 4]
    # 금액은 정확하도록 글자로 보낸다
    assert done["total_amount"] == expected["total_amount"].replace(",", "")
    assert done["corrected_total_amount"] is None
    [run] = done["runs"]
    assert run["model"] == "practice:claude-haiku-5-5" and run["input_tokens"] > 0
    [stored] = (tmp_path / "uploads").iterdir()
    assert stored.read_bytes() == ORDER.read_bytes() and "발주서" not in stored.name


def test_practice_mode_refuses_other_files(start: Start) -> None:
    api = start()
    document = api.get(f"/api/documents/{upload(api, pdf()).json()['id']}").json()
    assert document["status"] == "FAILED" and "연습 모드" in document["error"]


def test_photo_loses_location_before_saving(
    start: Start, tmp_path: Path, raw_order: dict[str, Any]
) -> None:
    client = FakeClient(raw_order)
    api = start(client)
    created = upload(api, photo(), "사진.jpg").json()
    [(sent, media_type)] = client.received
    [stored] = (tmp_path / "uploads").iterdir()
    shown = api.get(f"/api/documents/{created['id']}/file").content
    assert GPS in photo() and GPS not in sent
    assert media_type == "image/jpeg" and sent == stored.read_bytes() == shown
    assert api.get(f"/api/documents/{created['id']}").json()["status"] == "EXTRACTED"


@pytest.mark.parametrize(
    ("name", "data", "status"),
    [
        ("a.exe", b"MZ", 415),
        ("a.pdf", b"MZ", 415),
        ("a.pdf", pdf(6), 422),
        ("a.pdf", b"%PDF-" + b"0" * 10 * 1024 * 1024, 413),
    ],
)
def test_bad_file_leaves_nothing(
    start: Start, clean_engine: Engine, tmp_path: Path, name: str, data: bytes, status: int
) -> None:
    client = FakeClient()
    response = upload(start(client), data, name)
    assert response.status_code == status and isinstance(response.json()["detail"], str)
    assert client.received == [] and not (tmp_path / "uploads").exists()
    with Session(clean_engine) as session:
        assert session.scalar(select(func.count()).select_from(Document)) == 0


def test_failure_then_retry(start: Start, raw_order: dict[str, Any]) -> None:
    api = start(FakeClient(FatalLlmError("Claude 오류 (HTTP 401)"), raw_order))
    path = f"/api/documents/{upload(api, pdf()).json()['id']}"
    failed = api.get(path).json()
    assert (failed["status"], failed["error"]) == ("FAILED", "Claude 오류 (HTTP 401)")

    again = api.post(f"{path}/retry")
    assert again.status_code == 202
    assert (again.json()["status"], again.json()["error"]) == ("PROCESSING", None)
    done = api.get(path).json()
    assert (done["status"], len(done["lines"])) == ("EXTRACTED", 4)
    assert [run["error"] for run in done["runs"]] == ["Claude 오류 (HTTP 401)", None]

    assert api.post(f"{path}/retry").status_code == 409


def test_wrong_type_and_empty_result_fail(start: Start, raw_order: dict[str, Any]) -> None:
    api = start(FakeClient(raw_order, raw_order | {"lines": []}))
    wrong = upload(api, pdf(), doc_type="delivery_statement").json()["id"]
    empty = upload(api, pdf()).json()["id"]
    first, second = (api.get(f"/api/documents/{number}").json() for number in (wrong, empty))
    assert first["status"] == "FAILED" and "발주서로 보입니다" in first["error"]
    assert (second["status"], second["error"]) == ("FAILED", "품목을 찾지 못했습니다")
    # 실패해도 AI를 호출한 기록은 남는다
    assert len(first["runs"]) == 1 and first["lines"] == []


def test_unexpected_error_does_not_stay_processing(
    start: Start, clean_engine: Engine, raw_order: dict[str, Any]
) -> None:
    broken = raw_order | {"supplier": "이름\0"}  # PostgreSQL이 저장하지 못하는 글자
    api = start(FakeClient(broken))
    document = api.get(f"/api/documents/{upload(api, pdf()).json()['id']}").json()
    assert document["status"] == "FAILED" and "다시 시도" in document["error"]
    with Session(clean_engine) as session:
        assert session.scalar(select(func.count()).select_from(ExtractionRun)) == 1


def test_interrupted_document_fails_on_start(start: Start, clean_engine: Engine) -> None:
    api = start(FakeClient(FatalLlmError("오류")))
    path = f"/api/documents/{upload(api, pdf()).json()['id']}"
    with clean_engine.begin() as connection:
        connection.execute(text("UPDATE documents SET status = 'PROCESSING'"))
    document = start(FakeClient()).get(path).json()
    assert document["status"] == DocumentStatus.FAILED and "서버가 꺼졌습니다" in document["error"]


def test_missing_document(start: Start) -> None:
    api = start()
    assert api.get("/api/documents/1").status_code == 404
    assert api.post("/api/documents/1/retry").status_code == 404


def test_practice_is_default(monkeypatch: pytest.MonkeyPatch) -> None:
    assert load_settings().ai_mode is AiMode.PRACTICE
    monkeypatch.setenv("AI_MODE", "Live")
    with pytest.raises(ValueError, match="AI_MODE"):
        load_settings()


def test_live_mode_needs_claude_and_key(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
        create_client(AiMode.LIVE)
    monkeypatch.setenv("EXTRACTION_MODEL", "gemini-3.8-flash")
    with pytest.raises(ValueError, match="Claude"):
        create_client(AiMode.LIVE)


def test_list_shows_unused_and_failed_documents(start: Start) -> None:
    api = start()
    assert api.get("/api/documents").json() == []
    order = upload(api, ORDER.read_bytes()).json()["id"]
    statement = upload(
        api, (ORDER.parent / "delivery_statement.pdf").read_bytes(), doc_type="delivery_statement"
    ).json()["id"]
    failed = upload(api, pdf(1), "모르는 서류.pdf").json()["id"]

    found = api.get("/api/documents").json()
    assert [item["id"] for item in found] == [failed, statement, order]
    assert found[0]["status"] == "FAILED" and found[0]["error"]
    assert (found[2]["status"], found[2]["doc_type"]) == ("EXTRACTED", "purchase_order")
    assert "stored_name" not in found[0]
    assert [item["id"] for item in api.get("/api/documents?limit=1&offset=1").json()] == [statement]

    body = {"order_id": order, "statement_id": statement}
    assert api.post("/api/reconciliations", json=body).status_code == 202
    assert [item["id"] for item in api.get("/api/documents?unused=true").json()] == [failed]
    assert len(api.get("/api/documents").json()) == 3


def test_original_file(start: Start, tmp_path: Path) -> None:
    api = start()
    created = upload(api, ORDER.read_bytes(), '발주서 "1".pdf').json()["id"]
    response = api.get(f"/api/documents/{created}/file")
    assert response.content == ORDER.read_bytes()
    assert response.headers["content-type"] == PDF
    assert response.headers["content-disposition"].startswith("inline;")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert api.get("/api/documents/999/file").status_code == 404

    for path in (tmp_path / "uploads").iterdir():
        path.unlink()
    missing = api.get(f"/api/documents/{created}/file")
    assert (missing.status_code, missing.json()["detail"]) == (404, "원본 파일이 없습니다")
