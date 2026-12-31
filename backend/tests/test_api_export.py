"""처리 기록과 Excel 내려받기."""

from decimal import Decimal
from io import BytesIO
from typing import Any
from urllib.parse import unquote

from builders import ORDER, STATEMENT, row
from fastapi.testclient import TestClient
from openpyxl import Workbook, load_workbook
from test_api_documents import FakeClient, upload
from test_api_reconciliations import Start, compared, ok, raw, result, review
from test_api_reconciliations import start as start
from test_files import pdf


def history(api: TestClient) -> Any:
    return ok(api.get("/api/reconciliations/1/history"))


def download(api: TestClient) -> Workbook:
    response = api.get("/api/reconciliations/1/export")
    assert response.status_code == 200, response.text
    return load_workbook(BytesIO(response.content))


def table(book: Workbook, sheet: str, first: str) -> list[dict[str, Any]]:
    """제목 행을 찾아 그 아래를 {제목: 값}으로 바꾼다."""
    rows = list(book[sheet].iter_rows(values_only=True))
    start_row = next(number for number, item in enumerate(rows) if item[0] == first)
    return [dict(zip(rows[start_row], item, strict=True)) for item in rows[start_row + 1 :]]


def test_history_shows_what_was_done(start: Start) -> None:
    api, found = compared(
        start,
        [row("너트 M8", "10"), row("드릴비트 6mm")],
        [row("너트 M8", "20"), row("기리 6mm")],
        total_amount="9999",
    )
    assert history(api) == []
    nut = found["lines"][0]
    review(api, nut, "INQUIRE")
    path = f"/api/document-lines/{nut['statement_line']['id']}"
    ok(api.patch(path, json={"quantity": "10", "amount": "1000", "reason": "잘못 읽음"}))
    ok(api.patch("/api/documents/2", json={"total_amount": "2200"}))
    order_id, statement_id = (
        next(
            line[side]["id"]
            for line in found["lines"]
            if line[side] and line[side]["position"] == 2
        )
        for side in ("order_line", "statement_line")
    )
    body = {"order_line_id": order_id, "statement_line_id": statement_id}
    ok(api.post("/api/reconciliations/1/links", json=body))

    asked, corrected, total, linked = history(api)
    assert [item["action"] for item in (asked, corrected, total, linked)] == [
        "INQUIRE", "CORRECT", "CORRECT", "LINK",
    ]  # fmt: skip
    assert (asked["reason"], asked["order_line"]["item_name"]) == ("확인함", "너트 M8")
    assert (corrected["document_id"], corrected["reason"]) == (2, "잘못 읽음")
    assert corrected["changes"] == [
        {"field": "quantity", "before": "20", "after": "10"},
        {"field": "amount", "before": "2000", "after": "1000"},
    ]
    assert (total["document_id"], total["order_line"]) == (2, None)
    # 상대가 없던 행에 적은 기록이지만 연결한 두 품목을 모두 보여준다
    assert linked["order_line"]["item_name"] == "드릴비트 6mm"
    assert linked["statement_line"]["item_name"] == "기리 6mm"


def test_correcting_a_line_with_candidates_is_one_record(start: Start) -> None:
    api, found = compared(start, [row("너트 M8")], [row("너트 M8"), row("너트 M8")])
    assert [line["kind"] for line in found["lines"]] == ["CANDIDATE", "CANDIDATE"]
    line_id = found["lines"][0]["order_line"]["id"]
    ok(api.patch(f"/api/document-lines/{line_id}", json={"unit": "EA"}))
    [entry] = history(api)
    assert entry["changes"] == [{"field": "unit", "before": None, "after": "EA"}]


def test_excel_has_results_values_and_history(start: Start) -> None:
    api, found = compared(
        start,
        [row("너트 M8", "10", "1500"), row("볼트 M8", "10")],
        [row("너트 M8", "20", "1500"), row("볼트 M8", "7")],
    )
    nut, bolt = found["lines"][:2]
    ok(api.patch(f"/api/document-lines/{nut['statement_line']['id']}", json={"quantity": "15"}))
    review(api, bolt, "APPROVE")
    book = download(api)
    assert book.sheetnames == ["대조 결과", "읽은 값", "처리 기록"]

    info = {item[0]: item[1] for item in book["대조 결과"].iter_rows(max_row=7, values_only=True)}
    assert (info["상태"], info["처리하지 않은 항목"]) == ("확인 필요", 1)
    first, second = table(book, "대조 결과", "구분")[:2]
    assert first["결과"] == "수량 다름 / 계산이 맞지 않음, 원본 확인"
    assert (first["처리"], first["명세 수량"], first["수량 차이"]) == ("처리 필요", 15, 5)
    assert (second["처리"], second["이유"], second["수량 차이"]) == ("승인", "확인함", -3)

    corrected = [item for item in table(book, "읽은 값", "서류") if item["고친 값"] is not None]
    assert corrected == [
        {
            "서류": "거래명세서",
            "위치": "1쪽 1번째 품목",
            "항목": "수량",
            "AI가 읽은 값": 20,
            "고친 값": 15,
        }
    ]
    records = table(book, "처리 기록", "시각")
    assert [(item["처리"], item["바꾼 값"]) for item in records] == [
        ("수정", "수량: 20 → 15"),
        ("승인", None),
    ]


def test_text_in_documents_never_becomes_a_formula(start: Start) -> None:
    formula = '=HYPERLINK("http://example.com","너트")'
    api, _ = compared(start, [row(formula)], [row(formula), row("#N/A")])
    book = download(api)
    cells = [cell for sheet in book for line in sheet.iter_rows() for cell in line]
    assert {cell.data_type for cell in cells if cell.value == formula} == {"s"}
    assert not [cell for cell in cells if cell.data_type in ("f", "e")]


def test_long_numbers_are_not_rounded(start: Start) -> None:
    api, found = compared(start, [row("너트 M8")], [row("너트 M8")])
    line_id = found["lines"][0]["order_line"]["id"]
    exact = {"quantity": "12345678901234567.5", "unit_price": "0.125"}
    ok(api.patch(f"/api/document-lines/{line_id}", json=exact))
    line = table(download(api), "대조 결과", "구분")[0]
    assert line["발주 수량"] == "12345678901234567.5"
    assert Decimal(str(line["발주 단가"])) == Decimal("0.125")


def test_completion_time_fits_its_column(start: Start) -> None:
    """칸이 좁으면 Excel이 시각을 ####으로 보여준다."""
    api, _ = compared(start, [row("너트 M8")], [row("너트 M8")])
    ok(api.post("/api/reconciliations/1/complete"))
    sheet = download(api)["대조 결과"]
    assert sheet["A7"].value == "완료 시각" and sheet["B7"].is_date
    assert sheet.column_dimensions["B"].width >= 19


def test_file_name_is_safe(start: Start) -> None:
    order = raw(ORDER, [row("너트 M8")], order_no='../발주 "1"\r\n')
    api = start(FakeClient(order, raw(STATEMENT, [row("너트 M8")])))
    upload(api, pdf())
    ok(api.post("/api/reconciliations", json={"order_id": 1}), 202)
    ok(api.get("/api/reconciliations/1/export"), 409)  # 아직 비교하지 않았다
    upload(api, pdf(), doc_type=STATEMENT)
    ok(api.post("/api/reconciliations", json={"order_id": 1, "statement_id": 2}), 202)
    assert result(api)["status"] == "MATCHED"
    header = api.get("/api/reconciliations/1/export").headers["content-disposition"]
    assert unquote(header).endswith("filename*=UTF-8''대조_발주_1.xlsx")
    ok(api.get("/api/reconciliations/9/export"), 404)
    ok(api.get("/api/reconciliations/9/history"), 404)
