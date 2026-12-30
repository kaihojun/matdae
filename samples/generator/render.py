"""거래 데이터를 HTML 양식과 정답 형식으로 바꾼다."""

from decimal import Decimal
from html import escape
from typing import Any

from data import PURCHASE_ORDER, Document, SampleSet

_BASE_CSS = """
@page { size: A4; margin: 18mm; }
body { font-family: "Malgun Gothic", "Noto Sans KR", sans-serif; font-size: 11pt; color: #111; }
table { width: 100%; border-collapse: collapse; }
td.num, th.num { text-align: right; }
"""

_ORDER_CSS = """
h1 { text-align: center; letter-spacing: 12px; font-size: 24pt; }
.info td { padding: 4px 0; }
.items { margin-top: 20px; }
.items th, .items td { border: 1px solid #333; padding: 7px; }
.items th { background: #eee; }
.totals { width: 45%; margin: 18px 0 0 auto; }
.totals th, .totals td { border: 1px solid #333; padding: 6px; }
"""

_STATEMENT_CSS = """
h1 { font-size: 20pt; border-bottom: 3px solid #1f4e79; color: #1f4e79; padding-bottom: 6px; }
.parties { display: flex; gap: 16px; }
.parties div { flex: 1; border: 1px solid #1f4e79; padding: 8px; }
.items { margin-top: 18px; }
.items th { border-top: 2px solid #1f4e79; border-bottom: 1px solid #1f4e79; padding: 7px; }
.items td { border-bottom: 1px solid #ccc; padding: 7px; }
.totals { margin-top: 16px; text-align: right; }
.note { margin-top: 24px; border: 1px dashed #888; padding: 8px; }
"""

_BUSINESS_NO = "000-00-00000"


def money(value: Decimal) -> str:
    """천 단위 쉼표를 넣는다. 정수가 아니면 소수 자리를 그대로 둔다."""
    return f"{value:,.0f}" if value == value.to_integral_value() else f"{value.normalize():,f}"


def _cells(values: list[tuple[str, bool]], tag: str) -> str:
    return "".join(
        f'<{tag} class="num">{escape(text)}</{tag}>'
        if is_number
        else f"<{tag}>{escape(text)}</{tag}>"
        for text, is_number in values
    )


def _page(title: str, css: str, body: str) -> str:
    return (
        f'<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>{escape(title)}</title>'
        f"<style>{_BASE_CSS}{css}</style></head><body>{body}</body></html>"
    )


def _order_html(doc: Document) -> str:
    head = _cells(
        [
            ("No", False),
            ("품명", False),
            ("수량", True),
            ("단위", False),
            ("단가", True),
            ("금액", True),
        ],
        "th",
    )
    rows = "".join(
        "<tr>"
        + _cells(
            [
                (str(number), False),
                (line.item_name, False),
                (money(line.quantity), True),
                (line.unit or "", False),
                (money(line.unit_price), True),
                (money(line.amount), True),
            ],
            "td",
        )
        + "</tr>"
        for number, line in enumerate(doc.lines, start=1)
    )
    body = f"""
<h1>발주서</h1>
<table class="info">
<tr><td>발주번호: {escape(doc.order_no)}</td><td>발주일자: {escape(doc.date)}</td></tr>
<tr><td>발주처: {escape(doc.buyer)} ({_BUSINESS_NO})</td>
<td>공급처: {escape(doc.supplier)} ({_BUSINESS_NO})</td></tr>
</table>
<table class="items"><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table>
<table class="totals">
<tr><th>공급가액</th><td class="num">{money(doc.supply_amount)}</td></tr>
<tr><th>부가세</th><td class="num">{money(doc.tax_amount)}</td></tr>
<tr><th>합계</th><td class="num">{money(doc.total_amount)}</td></tr>
</table>"""
    return _page("발주서", _ORDER_CSS, body)


def _statement_html(doc: Document) -> str:
    head = _cells([("품목", False), ("단가", True), ("수량", True), ("공급가액", True)], "th")
    rows = "".join(
        "<tr>"
        + _cells(
            [
                (line.item_name, False),
                (money(line.unit_price), True),
                (money(line.quantity), True),
                (money(line.amount), True),
            ],
            "td",
        )
        + "</tr>"
        for line in doc.lines
    )
    note = f'<div class="note">비고: {escape(doc.note)}</div>' if doc.note else ""
    body = f"""
<h1>거래명세서</h1>
<p>명세서번호 {escape(doc.document_no)} / 거래일 {escape(doc.date)}
/ 발주번호 {escape(doc.order_no)}</p>
<div class="parties">
<div><b>공급자</b><br>{escape(doc.supplier)}<br>등록번호 {_BUSINESS_NO}</div>
<div><b>공급받는자</b><br>{escape(doc.buyer)}<br>등록번호 {_BUSINESS_NO}</div>
</div>
<table class="items"><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table>
<p class="totals">공급가액 {money(doc.supply_amount)}원 &nbsp; 세액 {money(doc.tax_amount)}원
&nbsp; <b>합계금액 {money(doc.total_amount)}원</b></p>
{note}"""
    return _page("거래명세서", _STATEMENT_CSS, body)


def to_html(doc: Document) -> str:
    return _order_html(doc) if doc.doc_type == PURCHASE_ORDER else _statement_html(doc)


def _number(value: Decimal) -> str:
    return format(value.normalize(), "f")


def _document_label(doc: Document) -> dict[str, Any]:
    return {
        "doc_type": doc.doc_type,
        "document_no": doc.document_no,
        "order_no": doc.order_no,
        "date": doc.date,
        "supplier": doc.supplier,
        "buyer": doc.buyer,
        "supply_amount": _number(doc.supply_amount),
        "tax_amount": _number(doc.tax_amount),
        "total_amount": _number(doc.total_amount),
        "lines": [
            {
                "page": 1,
                "line_no": number,
                "item_name": line.item_name,
                "spec": None,
                "quantity": _number(line.quantity),
                "unit": line.unit,
                "unit_price": _number(line.unit_price),
                "amount": _number(line.amount),
            }
            for number, line in enumerate(doc.lines, start=1)
        ],
    }


def to_labels(sample: SampleSet) -> dict[str, Any]:
    """정답 파일 내용. 숫자는 부동소수점 오차를 피하려고 문자열로 적는다."""
    return {
        "documents": {f"{doc.doc_type}.pdf": _document_label(doc) for doc in sample.documents},
        "matches": [
            {
                "order_line": match.order_line,
                "statement_line": match.statement_line,
                "codes": list(match.codes),
            }
            for match in sample.matches
        ],
    }
