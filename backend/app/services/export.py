"""대조 결과를 Excel 파일로 만든다."""

import re
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from io import BytesIO
from typing import Any

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.core.names import CHECK_NAMES, FIELD_NAMES, RESULT_NAMES
from app.core.schema import DocumentType, ExtractedLine
from app.core.validation import Check
from app.db.models import (
    Document,
    DocumentLine,
    LineKind,
    LinkedBy,
    Reconciliation,
    ReconciliationLine,
    ReconciliationStatus,
    ReviewAction,
)
from app.services.history import Entry
from app.services.reconciliation import HANDLED, effective, needs_action

# 윈도우에는 시간대 자료가 없을 수 있어 직접 적는다. 한국은 서머타임이 없다
KOREA = timezone(timedelta(hours=9))
MAX_DIGITS = 15
"""Excel이 숫자로 정확히 담는 자릿수. 넘으면 글자로 적는다."""

STATUS_NAMES = {
    ReconciliationStatus.NEEDS_REVIEW: "확인 필요",
    ReconciliationStatus.MATCHED: "모두 일치 (확인 전)",
    ReconciliationStatus.COMPLETED: "확인 완료",
}
KIND_NAMES = {
    LineKind.RESULT: "품목",
    LineKind.CANDIDATE: "후보",
    LineKind.DOCUMENT: "문서 계산",
}
ACTION_NAMES = {
    ReviewAction.APPROVE: "승인",
    ReviewAction.CORRECT: "수정",
    ReviewAction.INQUIRE: "문의",
    ReviewAction.LINK: "연결",
    ReviewAction.REJECT: "다른 품목",
}
TYPE_NAMES = {
    DocumentType.PURCHASE_ORDER: "발주서",
    DocumentType.DELIVERY_STATEMENT: "거래명세서",
}

HEADER = PatternFill("solid", fgColor="E7ECF3")
ATTENTION = PatternFill("solid", fgColor="FFF2CC")
Row = Sequence[Any]


def export(
    found: Reconciliation, lines: Sequence[ReconciliationLine], history: list[Entry]
) -> bytes:
    """lines는 화면에 보여주는 순서대로 받는다."""
    assert found.statement is not None
    book = Workbook()
    book.remove(book.active)
    _results(book, found, lines)
    _documents(book, (found.order, found.statement))
    _history(book, history)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def file_name(found: Reconciliation) -> str:
    """파일 이름에 쓸 수 없는 글자를 뺀다."""
    number = re.sub(r"[^\w.-]+", "_", found.order.order_no or "").strip("._")[:80]
    return f"대조_{number or found.id}.xlsx"


def _results(book: Workbook, found: Reconciliation, lines: Sequence[ReconciliationLine]) -> None:
    order, statement = found.order, found.statement
    assert statement is not None
    values = {
        document.id: {
            line.id: value
            for line, value in zip(document.lines, effective(document).lines, strict=True)
        }
        for document in (order, statement)
    }
    documents = {order.id: order, statement.id: statement}
    remaining = sum(needs_action(line) for line in lines)
    info: list[Row] = [
        ("발주번호", order.order_no),
        ("공급자", order.supplier),
        ("발주서", order.original_name),
        ("거래명세서", statement.original_name),
        ("상태", STATUS_NAMES[found.status]),
        ("처리하지 않은 항목", remaining),
        ("완료 시각", _local(found.completed_at)),
    ]
    if found.embedding_error:
        info.append(("품목 연결", found.embedding_error))
    header = (
        "구분", "결과", "처리", "이유",
        "발주 품목", "발주 규격", "발주 수량", "발주 단위", "발주 단가", "발주 금액",
        "명세 품목", "명세 규격", "명세 수량", "명세 단위", "명세 단가", "명세 금액",
        "수량 차이", "단가 차이", "계산한 값", "적힌 값", "연결",
    )  # fmt: skip
    rows = []
    for line in lines:
        done = next((item for item in reversed(line.reviews) if item.action in HANDLED), None)
        rows.append(
            (
                KIND_NAMES[line.kind],
                _describe(line, documents),
                "처리 필요" if needs_action(line) else done and ACTION_NAMES[done.action],
                done and done.reason,
                *_item(values[order.id].get(line.order_line_id or 0)),
                *_item(values[statement.id].get(line.statement_line_id or 0)),
                line.quantity_diff,
                line.unit_price_diff,
                line.expected,
                line.actual,
                {LinkedBy.AUTO: "자동", LinkedBy.MANUAL: "직접"}.get(line.linked_by)
                if line.linked_by
                else None,
            )
        )
    sheet = _sheet(book, "대조 결과", header, rows, info)
    first = len(info) + 3
    for number, line in enumerate(lines, start=first):
        if needs_action(line):
            for cell in sheet[number]:
                cell.fill = ATTENTION


def _describe(line: ReconciliationLine, documents: dict[int, Document]) -> str:
    if line.kind is LineKind.CANDIDATE:
        return "같은 품목인지 확인"
    if line.kind is LineKind.DOCUMENT:
        title = TYPE_NAMES[documents[line.document_id or 0].doc_type]
        if line.amount_check:
            return f"{title}: {CHECK_NAMES[line.amount_check]} 계산이 맞지 않음, 원본 확인"
        checks = ", ".join(CHECK_NAMES[Check(name)] for name in line.unchecked)
        return f"{title}: 값이 없어 확인하지 못함 ({checks})"
    parts = [RESULT_NAMES[code] for code in line.codes]
    if line.unchecked:
        names = ", ".join(FIELD_NAMES[name] for name in line.unchecked)
        parts.append(f"읽지 못한 값: {names}")
    return " / ".join(parts)


def _item(line: ExtractedLine | None) -> Row:
    if line is None:
        return (None,) * 6
    raw = line.raw
    return (raw.item_name, raw.spec, line.quantity, raw.unit, line.unit_price, line.amount)


def _documents(book: Workbook, documents: Sequence[Document]) -> None:
    """AI가 읽은 값과 고친 값을 나란히 적는다."""
    line_fields = ("item_name", "spec", "quantity", "unit", "unit_price", "amount")
    total_fields = ("supply_amount", "tax_amount", "total_amount")
    rows: list[Row] = []
    for document in documents:
        title = TYPE_NAMES[document.doc_type]
        for line in document.lines:
            place = f"{line.page}쪽 {line.position}번째 품목"
            rows += _values(title, place, line, line_fields)
        rows += _values(title, "문서 전체", document, total_fields)
    _sheet(book, "읽은 값", ("서류", "위치", "항목", "AI가 읽은 값", "고친 값"), rows)


def _values(
    title: str, place: str, target: Document | DocumentLine, fields: Sequence[str]
) -> list[Row]:
    return [
        (
            title,
            place,
            FIELD_NAMES[name],
            getattr(target, name),
            getattr(target, f"corrected_{name}"),
        )
        for name in fields
    ]


def _history(book: Workbook, history: list[Entry]) -> None:
    rows = [
        (
            _local(entry.created_at),
            ACTION_NAMES[entry.action],
            entry.order_line and entry.order_line.item_name,
            entry.statement_line and entry.statement_line.item_name,
            entry.document and TYPE_NAMES[entry.document.doc_type],
            "\n".join(
                f"{FIELD_NAMES[change.field]}: {change.before or '없음'} → {change.after or '없음'}"
                for change in entry.changes
            ),
            entry.reason,
        )
        for entry in history
    ]
    header = ("시각", "처리", "발주 품목", "명세 품목", "서류", "바꾼 값", "이유")
    _sheet(book, "처리 기록", header, rows)


def _local(value: datetime | None) -> datetime | None:
    """Excel에는 시간대가 없어 한국 시각으로 바꿔 적는다."""
    return value.astimezone(KOREA).replace(tzinfo=None, microsecond=0) if value else None


def _sheet(
    book: Workbook, title: str, header: Row, rows: Sequence[Row], info: Sequence[Row] = ()
) -> Any:
    sheet = book.create_sheet(title)
    table = [*info, *([()] if info else []), header, *rows]
    header_row = len(table) - len(rows)
    widths = [0] * len(header)
    for number, row in enumerate(table, start=1):
        for column, value in enumerate(row, start=1):
            if value is None or value == "":
                continue
            cell = sheet.cell(number, column)
            _write(cell, value)
            widths[column - 1] = max(widths[column - 1], _width(value))
            if number == header_row:
                cell.font, cell.fill = Font(bold=True), HEADER
            elif number < header_row:
                cell.font = Font(bold=column == 1)
                cell.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
    for column, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(column)].width = min(max(width + 2, 8), 50)
    sheet.freeze_panes = sheet.cell(header_row + 1, 1)
    return sheet


def _write(cell: Any, value: Any) -> None:
    if isinstance(value, Decimal) and len(value.as_tuple().digits) > MAX_DIGITS:
        value = f"{value:f}"
    if isinstance(value, str):
        cell.value = ILLEGAL_CHARACTERS_RE.sub("", value)
        # 서류에 적힌 글이 =로 시작해도 수식으로 실행되지 않게 한다
        cell.data_type = "s"
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        return
    cell.value = value
    cell.alignment = Alignment(vertical="top")
    if isinstance(value, Decimal):
        cell.number_format = "#,##0" if value == value.to_integral_value() else "#,##0.0#####"
    elif isinstance(value, datetime):
        cell.number_format = "yyyy-mm-dd hh:mm:ss"
        cell.alignment = Alignment(horizontal="left", vertical="top")


def _width(value: Any) -> int:
    """한글은 두 칸으로 센다."""
    if isinstance(value, datetime):
        return 19
    text = f"{value:,f}" if isinstance(value, Decimal) else str(value)
    return max(
        (sum(2 if ord(letter) > 0x1100 else 1 for letter in part) for part in text.split("\n")),
        default=0,
    )
