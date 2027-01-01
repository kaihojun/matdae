"""다른 브라우저가 올린 서류에 접근할 수 없는지 확인한다."""

from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from conftest import SAMPLES, VISITOR
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, update
from sqlalchemy.orm import Session
from test_api_documents import upload

from app.config import AiMode, Settings, load_settings
from app.db.models import Document
from app.main import create_app

BASELINE = SAMPLES / "baseline"
OTHER = {"matdae_visitor": "B" * 43}
STATEMENT = "delivery_statement"
# 번호로 남의 것을 가리킬 수 없는 기능. 새 기능은 여기 넣거나 주인을 확인해야 한다
OPEN = {("get", "/api/health"), ("post", "/api/visitor"), ("post", "/api/documents")}
LISTS = {("get", "/api/documents"), ("get", "/api/reconciliations")}
Visit = Callable[[dict[str, str] | None], TestClient]


@pytest.fixture
def app(clean_engine: Engine, tmp_path: Path) -> Iterator[FastAPI]:
    url = clean_engine.url.render_as_string(hide_password=False)
    made = create_app(Settings(url, tmp_path / "uploads", AiMode.PRACTICE))
    with TestClient(made):
        yield made


@pytest.fixture
def visit(app: FastAPI) -> Visit:
    return lambda cookies: TestClient(app, cookies=cookies)


@pytest.fixture
def mine(visit: Visit) -> TestClient:
    """서류 2장(1, 2)과 대조 1건(1)을 가진 사람."""
    api = visit(VISITOR)
    assert upload(api, (BASELINE / "purchase_order.pdf").read_bytes()).status_code == 202
    statement = (BASELINE / "delivery_statement.pdf").read_bytes()
    assert upload(api, statement, doc_type=STATEMENT).status_code == 202
    made = api.post("/api/reconciliations", json={"order_id": 1, "statement_id": 2})
    assert made.status_code == 202
    return api


def calls(app: FastAPI) -> list[tuple[str, str]]:
    paths: dict[str, dict[str, Any]] = app.openapi()["paths"]
    return [(method, path) for path, methods in paths.items() for method in methods]


def one(path: str) -> str:
    for name in ("document_id", "reconciliation_id", "line_id"):
        path = path.replace(f"{{{name}}}", "1")
    assert "{" not in path
    return path


@pytest.mark.parametrize("cookies", [None, OTHER, {"matdae_visitor": "짧은값".encode().hex()}])
def test_every_address_hides_others(
    app: FastAPI, visit: Visit, mine: TestClient, cookies: dict[str, str] | None
) -> None:
    def snapshot() -> list[Any]:
        paths = ("/api/documents/1", "/api/documents/2", "/api/reconciliations/1")
        return [mine.get(path).json() for path in (*paths, "/api/reconciliations/1/history")]

    before, other, checked = snapshot(), visit(cookies), 0
    for method, path in calls(app):
        if (method, path) in OPEN:
            continue
        body = None if method == "get" else {"order_id": 1, "statement_id": 2}
        response = other.request(method, one(path), json=body)
        if (method, path) in LISTS:
            assert response.json() == [], path
            assert len(mine.get(path).json()) > 0, path
        else:
            assert response.status_code == 404, (method, path, response.text)
            # 주인이 부르면 404가 아니다. 주소를 잘못 적어 통과한 것이 아님을 확인한다
            if method == "get":
                assert mine.get(one(path)).status_code == 200, path
        checked += 1
    assert checked >= 14
    assert snapshot() == before


def test_same_answer_for_hidden_and_missing(visit: Visit, mine: TestClient) -> None:
    other = visit(OTHER)
    for path in ("/api/documents/{}", "/api/documents/{}/file", "/api/reconciliations/{}"):
        hidden, missing = other.get(path.format(1)), other.get(path.format(999))
        assert (hidden.status_code, hidden.json()) == (missing.status_code, missing.json())


def test_cannot_mix_documents_of_two_people(visit: Visit, mine: TestClient) -> None:
    other = visit(OTHER)
    upload(other, (BASELINE / "purchase_order.pdf").read_bytes())
    upload(other, (BASELINE / "delivery_statement.pdf").read_bytes(), doc_type=STATEMENT)
    for api, order, statement in ((other, 3, 2), (other, 1, 4), (mine, 1, 4), (mine, 3, 2)):
        body = {"order_id": order, "statement_id": statement}
        assert api.post("/api/reconciliations", json=body).status_code == 404
    assert [item["id"] for item in other.get("/api/documents").json()] == [4, 3]
    assert [item["id"] for item in mine.get("/api/documents").json()] == [2, 1]


def test_old_documents_are_hidden_from_everyone(
    clean_engine: Engine, visit: Visit, mine: TestClient
) -> None:
    with Session(clean_engine) as session:
        session.execute(update(Document).values(owner=None))
        session.commit()
    for cookies in (None, VISITOR, OTHER, {"matdae_visitor": ""}):
        api = visit(cookies)
        assert api.get("/api/documents").json() == api.get("/api/reconciliations").json() == []
        assert api.get("/api/documents/1").status_code == 404


def test_cookie(clean_engine: Engine, visit: Visit) -> None:
    api = visit(None)
    refused = upload(api, b"%PDF-")
    assert refused.status_code == 401 and "쿠키" in refused.json()["detail"]

    first = api.post("/api/visitor")
    assert first.status_code == 204
    header = first.headers["set-cookie"]
    assert "HttpOnly" in header and "SameSite=lax" in header and "Max-Age=2592000" in header
    token = api.cookies["matdae_visitor"]
    api.post("/api/visitor")
    assert api.cookies["matdae_visitor"] == token  # 쓰던 값은 바뀌지 않는다
    assert visit(None).post("/api/visitor").headers["set-cookie"] != header

    data = (BASELINE / "purchase_order.pdf").read_bytes()
    assert upload(api, data).status_code == 202
    with Session(clean_engine) as session:
        owner = session.scalar(select(Document.owner))
    assert owner is not None and len(owner) == 64 and token not in owner
    # DB에 적힌 표시를 쿠키로 보내도 주인이 되지 않는다
    assert visit({"matdae_visitor": owner}).get("/api/documents").json() == []


def test_other_site_cannot_replace_cookie(visit: Visit) -> None:
    for site, status in (("cross-site", 403), ("same-site", 403), ("same-origin", 204)):
        response = visit(None).post("/api/visitor", headers={"Sec-Fetch-Site": site})
        assert (response.status_code, "set-cookie" in response.headers) == (status, status == 204)


def test_https_cookie(clean_engine: Engine, tmp_path: Path) -> None:
    url = clean_engine.url.render_as_string(hide_password=False)
    settings = Settings(url, tmp_path, AiMode.PRACTICE, cookie_secure=True)
    with TestClient(create_app(settings), base_url="https://testserver") as api:
        header = api.post("/api/visitor").headers["set-cookie"]
        assert header.startswith("__Host-matdae_visitor=")
        assert "Secure" in header and "Path=/" in header and "Domain" not in header
        assert upload(api, (BASELINE / "purchase_order.pdf").read_bytes()).status_code == 202
        assert len(api.get("/api/documents").json()) == 1


def test_cookie_setting(monkeypatch: pytest.MonkeyPatch) -> None:
    assert load_settings().cookie_secure is False
    monkeypatch.setenv("COOKIE_SECURE", "true")
    assert load_settings().cookie_secure is True
    monkeypatch.setenv("COOKIE_SECURE", "yes")
    with pytest.raises(ValueError, match="COOKIE_SECURE"):
        load_settings()
