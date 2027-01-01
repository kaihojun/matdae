"""대조부터 완료까지. 실제 PostgreSQL과 가짜 AI를 쓴다.

TestClient는 백그라운드 작업이 끝난 뒤 돌아오므로 바로 결과를 볼 수 있다.
"""

from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest
from builders import ORDER, STATEMENT, document, row
from conftest import SAMPLES, VISITOR
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from test_api_documents import FakeClient, upload
from test_files import pdf

from app.config import AiMode, Settings
from app.llm.base import LlmClient, TransientLlmError
from app.llm.embeddings import Vector
from app.main import create_app, create_meaning
from app.services.meaning import Meaning

BASELINE = SAMPLES / "baseline"
Json = dict[str, Any]
Start = Callable[..., TestClient]


@pytest.fixture
def start(clean_engine: Engine, tmp_path: Path) -> Iterator[Start]:
    opened: list[TestClient] = []

    def run(client: LlmClient | None = None, meaning: Meaning | None = None) -> TestClient:
        url = clean_engine.url.render_as_string(hide_password=False)
        settings = Settings(url, tmp_path / "uploads", AiMode.PRACTICE)
        api = TestClient(create_app(settings, client, meaning), cookies=VISITOR)
        api.__enter__()
        opened.append(api)
        return api

    yield run
    for api in opened:
        api.__exit__(None, None, None)


def raw(doc_type: str, rows: Sequence[Json], **totals: str | None) -> Json:
    result: Json = document(doc_type, *rows, **totals).raw.model_dump(mode="json")
    return result


def ok(response: Any, status: int = 200) -> Any:
    assert response.status_code == status, response.text
    return response.json()


def result(api: TestClient, number: int = 1) -> Any:
    return ok(api.get(f"/api/reconciliations/{number}"))


def compared(
    start: Start,
    order: Sequence[Json],
    statement: Sequence[Json],
    meaning: Meaning | None = None,
    **totals: str | None,
) -> tuple[TestClient, Any]:
    """두 서류를 올려 대조한 결과. 서류 번호는 1과 2, 대조 번호는 1이다."""
    client = FakeClient(raw(ORDER, order), raw(STATEMENT, statement, **totals))
    api = start(client, meaning)
    upload(api, pdf())
    upload(api, pdf(), doc_type=STATEMENT)
    ok(api.post("/api/reconciliations", json={"order_id": 1, "statement_id": 2}), 202)
    return api, result(api)


def rows(found: Json, kind: str = "RESULT") -> list[Any]:
    return [
        (
            line["order_line"] and line["order_line"]["position"],
            line["statement_line"] and line["statement_line"]["position"],
            line["codes"],
        )
        for line in found["lines"]
        if line["kind"] == kind
    ]


def review(api: TestClient, line: Json, action: str, status: int = 200) -> Any:
    body = {"action": action, "reason": "확인함"}
    return ok(api.post(f"/api/reconciliation-lines/{line['id']}/reviews", json=body), status)


def test_baseline_from_upload_to_completion(start: Start) -> None:
    api = start()
    upload(api, (BASELINE / "purchase_order.pdf").read_bytes())
    waiting = ok(api.post("/api/reconciliations", json={"order_id": 1}), 202)
    assert (waiting["status"], waiting["statement"]) == ("WAITING", None)
    ok(api.post("/api/reconciliations/1/complete"), 409)

    upload(api, (BASELINE / "delivery_statement.pdf").read_bytes(), doc_type=STATEMENT)
    joined = ok(api.post("/api/reconciliations", json={"order_id": 1, "statement_id": 2}), 202)
    assert (joined["id"], joined["status"]) == (1, "PROCESSING")

    found = result(api)
    assert (found["status"], found["remaining"]) == ("NEEDS_REVIEW", 2)
    assert rows(found) == [
        (1, 1, ["QTY_DIFF"]),
        (2, 2, ["MATCH"]),
        (3, 3, ["PRICE_DIFF"]),
        (4, 4, ["MATCH"]),
    ]
    quantity, _, price, _ = found["lines"]
    assert (quantity["quantity_diff"], price["unit_price_diff"]) == ("-10", "5")
    assert found["embedding_error"] is None  # 규칙으로 모두 이어 임베딩이 필요 없다

    refused = ok(api.post("/api/reconciliations/1/complete"), 409)
    assert refused == {
        "detail": "처리하지 않은 항목이 2개 있습니다",
        "line_ids": [quantity["id"], price["id"]],
    }
    review(api, quantity, "APPROVE")
    assert review(api, price, "INQUIRE")["remaining"] == 0
    done = ok(api.post("/api/reconciliations/1/complete"))
    assert done["status"] == "COMPLETED" and done["completed_at"]

    # 완료한 뒤에는 바꿀 수 없다
    review(api, quantity, "APPROVE", 409)
    ok(api.post("/api/reconciliations/1/complete"), 409)
    ok(api.patch("/api/documents/1", json={"total_amount": "1"}), 409)
    [summary] = ok(api.get("/api/reconciliations"))
    assert (summary["id"], summary["order"]["order_no"]) == (1, "PO-2026-0001")


def test_all_match_still_needs_completion(start: Start) -> None:
    api, found = compared(start, [row("너트 M8")], [row("너트 M8")])
    assert (found["status"], found["remaining"], found["completed_at"]) == ("MATCHED", 0, None)
    assert ok(api.post("/api/reconciliations/1/complete"))["status"] == "COMPLETED"


def test_correction_keeps_ai_value_and_other_reviews(start: Start) -> None:
    api, found = compared(
        start,
        [row("너트 M8", "10"), row("볼트 M8", "10")],
        [row("너트 M8", "70", amount="1000"), row("볼트 M8", "20")],
    )
    wrong, other = found["lines"][:2]
    assert wrong["codes"] == ["QTY_DIFF", "AMOUNT_ERROR"]
    review(api, wrong, "APPROVE")
    review(api, other, "APPROVE")

    path = f"/api/document-lines/{wrong['statement_line']['id']}"
    changed = ok(api.patch(path, json={"quantity": "11", "reason": "흐린 글자"}))
    line = changed["lines"][0]
    assert (line["quantity"], line["corrected_quantity"]) == ("70", "11")

    after = result(api)
    new, same = after["lines"][:2]
    # 고친 행은 다시 확인해야 하고, 다른 행의 처리는 남는다
    assert (new["codes"], new["quantity_diff"]) == (["QTY_DIFF", "AMOUNT_ERROR"], "1")
    assert new["id"] != wrong["id"] and new["needs_action"]
    assert same["id"] == other["id"] and not same["needs_action"]
    review(api, wrong, "APPROVE", 409)  # 바뀌기 전의 결과

    ok(api.patch(path, json={"quantity": "10"}))
    assert result(api)["lines"][0]["codes"] == ["MATCH"]
    ok(api.patch(path, json={"quantity": None}))  # 고친 값을 지우면 AI가 읽은 값으로 돌아간다
    assert result(api)["lines"][0]["quantity_diff"] == "60"


def test_correction_with_same_difference_needs_review_again(start: Start) -> None:
    api, found = compared(start, [row("너트 M8", "10")], [row("너트 M8", "20")])
    [line] = found["lines"]
    review(api, line, "APPROVE")
    ok(api.patch(f"/api/document-lines/{line['statement_line']['id']}", json={"unit": "EA"}))
    [after] = result(api)["lines"]
    assert after["codes"] == line["codes"] and after["needs_action"]


def test_wrong_total_is_corrected(start: Start) -> None:
    """합계 대신 총 미수금을 읽은 경우."""
    api, found = compared(start, [row("너트 M8")], [row("너트 M8")], total_amount="9999")
    [problem] = [line for line in found["lines"] if line["kind"] == "DOCUMENT"]
    assert (problem["document_id"], problem["amount_check"]) == (2, "total")
    assert (problem["expected"], problem["actual"]) == ("1100", "9999")
    changed = ok(api.patch("/api/documents/2", json={"total_amount": "1,100"}))
    assert (changed["total_amount"], changed["corrected_total_amount"]) == ("9999", "1100")
    assert result(api)["status"] == "MATCHED"


def test_unread_values_are_not_shown_as_match(start: Start) -> None:
    api, found = compared(
        start, [row("너트 M8")], [row("너트 M8", amount=None)], supply_amount=None
    )
    [line, totals] = found["lines"]
    assert (line["codes"], line["unchecked"]) == ([], ["amount"])
    assert (totals["codes"], totals["unchecked"]) == ([], ["supply_sum", "total", "tax"])
    assert found["remaining"] == 2


def test_candidate_must_be_decided(start: Start) -> None:
    api, found = compared(start, [row("너트 M8")], [row("너트 M8", "20"), row("너트 M8", "10")])
    first, second = found["lines"]
    assert rows(found, "CANDIDATE") == [(1, 1, []), (1, 2, [])]
    review(api, first, "APPROVE", 409)
    ok(api.post("/api/reconciliations/1/complete"), 409)

    after = review(api, second, "LINK")
    assert rows(after) == [(1, 2, ["MATCH"]), (None, 1, ["EXTRA"])]
    assert after["lines"][0]["linked_by"] == "MANUAL"


def test_rejected_candidates_become_missing_and_extra(start: Start) -> None:
    api, found = compared(start, [row("너트 M8")], [row("너트 M8"), row("너트 M8")])
    for line in found["lines"]:
        found = review(api, line, "REJECT")
        if len(found["lines"]) == 2:  # 하나를 거절해 남은 하나가 자동으로 이어졌다
            break
    assert rows(found) == [(1, 2, ["MATCH"]), (None, 1, ["EXTRA"])]
    # 자동으로 이은 것도 잘못됐으면 끊을 수 있다
    found = review(api, found["lines"][0], "REJECT")
    assert rows(found) == [(1, None, ["MISSING"]), (None, 1, ["EXTRA"]), (None, 2, ["EXTRA"])]


def test_link_by_hand(start: Start) -> None:
    api, found = compared(
        start, [row("드릴비트 6mm"), row("너트 M8")], [row("기리 6mm"), row("너트 M8")]
    )
    assert rows(found) == [(1, None, ["MISSING"]), (2, 2, ["MATCH"]), (None, 1, ["EXTRA"])]
    assert "연습 모드" in found["embedding_error"]
    ids = {
        (side, line[side]["position"]): line[side]["id"]
        for line in found["lines"]
        for side in ("order_line", "statement_line")
        if line[side]
    }

    def link(order: int, statement: int, status: int = 200) -> Any:
        body = {
            "order_line_id": ids["order_line", order],
            "statement_line_id": ids["statement_line", statement],
        }
        return ok(api.post("/api/reconciliations/1/links", json=body), status)

    link(1, 2, 409)  # 너트는 이미 연결돼 있다
    linked = link(1, 1)
    assert rows(linked) == [(1, 1, ["MATCH"]), (2, 2, ["MATCH"])]
    assert (linked["status"], linked["embedding_error"]) == ("MATCHED", None)
    # 연결을 끊었다가 다시 이으면 마지막 결정을 따른다
    assert len(review(api, linked["lines"][0], "REJECT")["lines"]) == 3
    assert rows(link(1, 1)) == [(1, 1, ["MATCH"]), (2, 2, ["MATCH"])]
    swapped = {"order_line_id": ids["statement_line", 1], "statement_line_id": 1}
    ok(api.post("/api/reconciliations/1/links", json=swapped), 404)


def test_embedding_failure_falls_back_to_rules(start: Start) -> None:
    calls: list[list[str]] = []

    def embed(texts: Sequence[str]) -> list[Vector]:
        calls.append(list(texts))
        if len(calls) == 1:
            raise TransientLlmError("Gemini 임베딩 오류 (HTTP 503)")
        return [[1.0, 0.0] for _ in texts]

    api, found = compared(start, [row("드릴비트 6mm")], [row("기리 6mm", "20")], Meaning(embed))
    assert rows(found) == [(1, None, ["MISSING"]), (None, 1, ["EXTRA"])]
    assert "HTTP 503" in found["embedding_error"]

    ok(api.post("/api/reconciliations/1/retry"), 202)
    again = result(api)
    assert rows(again) == [(1, 1, ["QTY_DIFF"])]
    assert (again["lines"][0]["linked_by"], again["embedding_error"]) == ("AUTO", None)
    # 같은 이름은 다시 보내지 않는다
    line_id = again["lines"][0]["statement_line"]["id"]
    ok(api.patch(f"/api/document-lines/{line_id}", json={"unit": "EA"}))
    assert rows(result(api)) == [(1, 1, ["QTY_DIFF"])] and len(calls) == 2
    ok(api.post("/api/reconciliations/1/retry"), 409)


def test_one_order_with_two_statements(start: Start) -> None:
    answers = [raw(ORDER, [row("너트 M8")]), *[raw(STATEMENT, [row("너트 M8", "5")])] * 2]
    api = start(FakeClient(*answers))
    upload(api, pdf())
    for number in (2, 3):
        upload(api, pdf(), doc_type=STATEMENT)
        ok(api.post("/api/reconciliations", json={"order_id": 1, "statement_id": number}), 202)
    line_id = result(api)["lines"][0]["order_line"]["id"]
    ok(api.patch(f"/api/document-lines/{line_id}", json={"quantity": "5", "amount": "500"}))
    totals = {"supply_amount": "500", "tax_amount": "50", "total_amount": "550"}
    ok(api.patch("/api/documents/1", json=totals))
    assert [item["status"] for item in ok(api.get("/api/reconciliations"))] == ["MATCHED"] * 2
    assert [item["id"] for item in ok(api.get("/api/reconciliations?limit=1&offset=1"))] == [1]


def test_wrong_pairs_are_refused(start: Start) -> None:
    api, _ = compared(start, [row("너트 M8")], [row("너트 M8")])
    failed = upload(api, b"%PDF-", "깨진.pdf").status_code
    assert failed == 422
    for body, status in (
        ({"order_id": 1, "statement_id": 2}, 409),
        ({"order_id": 2, "statement_id": 1}, 409),
        ({"order_id": 1, "statement_id": 1}, 409),
        ({"order_id": 9}, 404),
        ({}, 422),
    ):
        ok(api.post("/api/reconciliations", json=body), status)
    ok(api.post("/api/reconciliations", json={"order_id": 1}), 202)
    ok(api.post("/api/reconciliations", json={"order_id": 1}), 409)
    ok(api.get("/api/reconciliations/9"), 404)


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"reason": "이유만"},
        {"quantity": 1.5},
        {"quantity": "약 10"},
        {"quantity": ""},
        {"quantity": "NaN"},
        {"quantity": True},
        {"item_name": "  "},
        {"item_name": "이름\0"},
        {"id": 3},
    ],
)
def test_bad_correction_is_refused(start: Start, body: Json) -> None:
    api = start(FakeClient(raw(ORDER, [row("너트 M8")])))
    upload(api, pdf())
    assert api.patch("/api/document-lines/1", json=body).status_code == 422
    line = ok(api.get("/api/documents/1"))["lines"][0]
    assert line["corrected_quantity"] is line["corrected_item_name"] is None


def test_history_is_kept(start: Start, clean_engine: Engine) -> None:
    api, found = compared(start, [row("너트 M8", "10")], [row("너트 M8", "20")])
    [line] = found["lines"]
    review(api, line, "INQUIRE")
    ok(
        api.patch(
            f"/api/document-lines/{line['statement_line']['id']}",
            json={"quantity": "10", "reason": "잘못 읽음"},
        )
    )
    with clean_engine.connect() as connection:
        saved = connection.execute(
            text("SELECT action, reason, before ->> 'quantity', after ->> 'quantity' FROM reviews")
        )
        assert [tuple(item) for item in saved] == [
            ("INQUIRE", "확인함", None, None),
            ("CORRECT", "잘못 읽음", "20", "10"),
        ]
        ended = connection.scalar(
            text("SELECT count(*) FROM reconciliation_lines WHERE superseded_at IS NOT NULL")
        )
        assert ended == 1


def test_interrupted_and_broken_comparison_can_be_retried(
    start: Start, clean_engine: Engine
) -> None:
    def broken(texts: Sequence[str]) -> list[Vector]:
        raise RuntimeError("예상하지 못한 오류")

    api, found = compared(start, [row("드릴비트 6mm")], [row("기리 6mm")], Meaning(broken))
    assert found["status"] == "FAILED" and "다시 시도" in found["error"]
    ok(api.post("/api/reconciliations/1/complete"), 409)
    with clean_engine.begin() as connection:
        connection.execute(text("UPDATE reconciliations SET status = 'PROCESSING'"))

    api = start(FakeClient())
    assert "서버가 꺼졌습니다" in result(api)["error"]
    ok(api.post("/api/reconciliations/1/retry"), 202)
    again = result(api)
    assert (again["status"], again["error"]) == ("NEEDS_REVIEW", None)


def test_embedding_is_used_only_with_key(monkeypatch: pytest.MonkeyPatch) -> None:
    assert create_meaning(AiMode.LIVE).embed is None
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    assert create_meaning(AiMode.LIVE).embed is not None
    assert create_meaning(AiMode.PRACTICE).embed is None
