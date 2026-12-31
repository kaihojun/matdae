"""서류 양식. 거래 데이터를 HTML로 바꾼다.

이름이 _d로 끝나는 양식은 첫 평가용(test), _e로 끝나는 양식은 두 번째 평가용(test2)에만 쓴다.
"""

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from html import escape

from data import Document, Line

BUSINESS_NO = "000-00-00000"
_ADDRESS = "샘플시 샘플구 샘플로 1"
_OWNER = "김샘플"

_BASE_CSS = """
@page { size: A4; margin: 16mm; }
* { box-sizing: border-box; }
body { font-family: "Malgun Gothic", "Noto Sans KR", sans-serif; font-size: 10.5pt;
  color: #111; margin: 0; }
table { width: 100%; border-collapse: collapse; }
thead { display: table-header-group; }
tr { break-inside: avoid; }
.num { text-align: right; }
.mid { text-align: center; }
"""


@dataclass(frozen=True)
class Column:
    title: str
    value: Callable[[int, Line], str]
    align: str = ""


@dataclass(frozen=True)
class Layout:
    title: str
    body: Callable[[Document, "Layout"], str]
    css: str
    columns: tuple[Column, ...]
    has_spec: bool
    has_unit: bool

    def item_text(self, line: Line) -> str:
        """품목명 칸에 적히는 글자."""
        if line.spec and not self.has_spec:
            return f"{line.item_name} {line.spec}"
        return line.item_name


def money(value: Decimal) -> str:
    """천 단위 쉼표를 넣는다. 정수가 아니면 소수 자리를 그대로 둔다."""
    return f"{value:,.0f}" if value == value.to_integral_value() else f"{value.normalize():,f}"


def _items(doc: Document, layout: Layout, footer: str = "") -> str:
    def cell(tag: str, text: str, align: str) -> str:
        return f'<{tag} class="{align}">{escape(text)}</{tag}>'

    head = "".join(cell("th", column.title, column.align) for column in layout.columns)
    rows = [
        "<tr>" + "".join(cell("td", c.value(n, line), c.align) for c in layout.columns) + "</tr>"
        for n, line in enumerate(doc.lines, start=1)
    ]

    def table(body: list[str], end: str) -> str:
        return (
            f'<table class="items"><thead><tr>{head}</tr></thead>'
            f"<tbody>{''.join(body)}{end}</tbody></table>"
        )

    if doc.first_page_rows is None:
        return table(rows, footer)
    # 정답에 쪽 번호를 적을 수 있도록 나누는 위치를 정해 둔다
    first, second = rows[: doc.first_page_rows], rows[doc.first_page_rows :]
    return (
        f'{table(first, "")}<p class="num">다음 쪽에 계속</p>'
        f'<div style="break-before: page"></div>{table(second, footer)}'
    )


def _blank_rows(doc: Document, layout: Layout, rows: int) -> str:
    """양식지처럼 표를 rows줄까지 빈 줄로 채운다."""
    used = len(doc.lines) - (doc.first_page_rows or 0)
    return f"<tr>{'<td>&nbsp;</td>' * len(layout.columns)}</tr>" * max(0, rows - used)


def _note(doc: Document) -> str:
    return f'<div class="note">비고: {escape(doc.note)}</div>' if doc.note else ""


def to_html(doc: Document) -> str:
    layout = LAYOUTS[doc.layout]
    return (
        f'<!doctype html><html lang="ko"><head><meta charset="utf-8">'
        f"<title>{escape(layout.title)}</title><style>{_BASE_CSS}{layout.css}</style></head>"
        f"<body>{layout.body(doc, layout)}{_note(doc)}</body></html>"
    )


# 열에 들어가는 값


def _no(number: int, line: Line) -> str:
    return str(number)


def _name(number: int, line: Line) -> str:
    return line.item_name


def _name_with_spec(number: int, line: Line) -> str:
    return f"{line.item_name} {line.spec}" if line.spec else line.item_name


def _spec(number: int, line: Line) -> str:
    return line.spec or ""


def _quantity(number: int, line: Line) -> str:
    return money(line.quantity)


def _unit(number: int, line: Line) -> str:
    return line.unit or ""


def _quantity_with_unit(number: int, line: Line) -> str:
    return f"{money(line.quantity)} {line.unit or ''}".strip()


def _price(number: int, line: Line) -> str:
    return money(line.unit_price)


def _amount(number: int, line: Line) -> str:
    return money(line.amount)


def _line_tax(number: int, line: Line) -> str:
    return money(line.amount / 10)


def _won(value: Callable[[int, Line], str]) -> Callable[[int, Line], str]:
    return lambda number, line: value(number, line) + "원"


def _empty(number: int, line: Line) -> str:
    return ""


# 발주서


def _order_a(doc: Document, layout: Layout) -> str:
    return f"""
<h1>발주서</h1>
<table class="info">
<tr><td>발주번호: {escape(doc.order_no)}</td><td>발주일자: {escape(doc.date)}</td></tr>
<tr><td>발주처: {escape(doc.buyer)} ({BUSINESS_NO})</td>
<td>공급처: {escape(doc.supplier)} ({BUSINESS_NO})</td></tr>
</table>
{_items(doc, layout)}
<table class="totals">
<tr><th>공급가액</th><td class="num">{money(doc.supply_amount)}</td></tr>
<tr><th>부가세</th><td class="num">{money(doc.tax_amount)}</td></tr>
<tr><th>합계</th><td class="num">{money(doc.total_amount)}</td></tr>
</table>"""


def _order_b(doc: Document, layout: Layout) -> str:
    span = len(layout.columns) - 1
    footer = "".join(
        f'<tr class="sum"><td colspan="{span}">{title}</td><td class="num">{money(value)}</td></tr>'
        for title, value in (
            ("공급가액 계", doc.supply_amount),
            ("부가가치세", doc.tax_amount),
            ("총 발주금액", doc.total_amount),
        )
    )
    return f"""
<div class="top"><h1>발 주 서</h1>
<table class="sign"><tr><th>담당</th><th>검토</th><th>승인</th></tr>
<tr><td></td><td></td><td></td></tr></table></div>
<p class="to"><b>{escape(doc.supplier)}</b> 귀중</p>
<p>아래와 같이 발주하오니 납기 내 납품하여 주시기 바랍니다.</p>
<table class="info">
<tr><th>발주 No.</th><td>{escape(doc.order_no)}</td><th>발주일</th><td>{escape(doc.date)}</td></tr>
<tr><th>발주회사</th><td>{escape(doc.buyer)}</td><th>등록번호</th><td>{BUSINESS_NO}</td></tr>
</table>
{_items(doc, layout, footer)}"""


def _order_c(doc: Document, layout: Layout) -> str:
    return f"""
<h1>구매발주서</h1>
<div class="parties">
<table><tr><th colspan="2">수신 (공급업체)</th></tr>
<tr><th>상호</th><td>{escape(doc.supplier)}</td></tr>
<tr><th>등록번호</th><td>{BUSINESS_NO}</td></tr></table>
<table><tr><th colspan="2">발신 (구매업체)</th></tr>
<tr><th>상호</th><td>{escape(doc.buyer)}</td></tr>
<tr><th>등록번호</th><td>{BUSINESS_NO}</td></tr></table>
</div>
<table class="total"><tr><th>발주번호</th><td>{escape(doc.order_no)}</td>
<th>작성일</th><td>{escape(doc.date)}</td></tr>
<tr><th>합계금액<br><small>(VAT 포함)</small></th><td colspan="3" class="big">
₩{money(doc.total_amount)}</td></tr></table>
{_items(doc, layout)}
<p class="num">공급가액 {money(doc.supply_amount)} &nbsp;/&nbsp; VAT {money(doc.tax_amount)}</p>
<p class="terms">1. 납품 시 거래명세서를 함께 보내 주십시오.<br>
2. 수량이나 단가가 다르면 납품 전에 연락 바랍니다.</p>"""


def _order_d(doc: Document, layout: Layout) -> str:
    return f"""
<div class="head"><div><h1>PURCHASE ORDER</h1><span>발주서</span></div>
<div class="num">P/O No. <b>{escape(doc.order_no)}</b><br>Date {escape(doc.date)}</div></div>
<div class="line"><div><small>구매자 BUYER</small><br><b>{escape(doc.buyer)}</b><br>
{_ADDRESS}<br>{BUSINESS_NO}</div>
<div><small>공급자 SUPPLIER</small><br><b>{escape(doc.supplier)}</b><br>
{_ADDRESS}<br>{BUSINESS_NO}</div></div>
{_items(doc, layout)}
<table class="totals"><tr><td>공급가 합계</td><td>세액 (10%)</td><td>총액</td></tr>
<tr><td>₩{money(doc.supply_amount)}</td><td>₩{money(doc.tax_amount)}</td>
<td><b>₩{money(doc.total_amount)}</b></td></tr></table>"""


def _order_e(doc: Document, layout: Layout) -> str:
    return f"""
<div class="bar">물품 발주 내역서</div>
<div class="cols"><table class="info">
<tr><th>주문번호</th><td>{escape(doc.order_no)}</td></tr>
<tr><th>주문일</th><td>{escape(doc.date)}</td></tr>
<tr><th>주문자</th><td>{escape(doc.buyer)} / {BUSINESS_NO}</td></tr>
<tr><th>납품업체</th><td>{escape(doc.supplier)} / {BUSINESS_NO}</td></tr>
<tr><th>납품장소</th><td>{_ADDRESS}</td></tr></table>
<table class="totals">
<tr><th>공급가</th><td>{money(doc.supply_amount)}</td></tr>
<tr><th>부가세</th><td>{money(doc.tax_amount)}</td></tr>
<tr class="big"><th>주문총액</th><td>{money(doc.total_amount)}</td></tr></table></div>
{_items(doc, layout)}
<p class="end">- 이하 여백 -</p>
<p class="contact">담당 {_OWNER} | 전화 000-0000-0000 | 대금 지급: 월말 마감 후 익월 10일</p>"""


# 거래명세서


def _statement_a(doc: Document, layout: Layout) -> str:
    return f"""
<h1>거래명세서</h1>
<p>명세서번호 {escape(doc.document_no)} / 거래일 {escape(doc.date)}
/ 발주번호 {escape(doc.order_no)}</p>
<div class="parties">
<div><b>공급자</b><br>{escape(doc.supplier)}<br>등록번호 {BUSINESS_NO}</div>
<div><b>공급받는자</b><br>{escape(doc.buyer)}<br>등록번호 {BUSINESS_NO}</div>
</div>
{_items(doc, layout)}
<p class="totals">공급가액 {money(doc.supply_amount)}원 &nbsp; 세액 {money(doc.tax_amount)}원
&nbsp; <b>합계금액 {money(doc.total_amount)}원</b></p>"""


def _statement_b(doc: Document, layout: Layout) -> str:
    def party(title: str, name: str) -> str:
        return f"""<table><tr><th rowspan="3" class="side">{title}</th>
<th>등록번호</th><td colspan="3">{BUSINESS_NO}</td></tr>
<tr><th>상호</th><td>{escape(name)}</td><th>성명</th><td>{_OWNER}</td></tr>
<tr><th>주소</th><td colspan="3">{_ADDRESS}</td></tr></table>"""

    return f"""
<h1>거 래 명 세 표</h1>
<table class="nos"><tr><td>No. {escape(doc.document_no)}</td>
<td class="mid">거래일자 {escape(doc.date)}</td>
<td class="num">발주번호 {escape(doc.order_no)}</td></tr></table>
<div class="parties">{party("공<br>급<br>자", doc.supplier)}
{party("공급<br>받는<br>자", doc.buyer)}</div>
{_items(doc, layout)}
<table class="sum"><tr><th>공급가액</th><td>{money(doc.supply_amount)}</td>
<th>세액</th><td>{money(doc.tax_amount)}</td>
<th>합계</th><td><b>{money(doc.total_amount)}</b></td>
<th>인수자</th><td class="sign">(인)</td></tr></table>"""


def _statement_c(doc: Document, layout: Layout) -> str:
    return f"""
<div class="head"><div><b class="brand">{escape(doc.supplier)}</b><br>
<small>사업자등록번호 {BUSINESS_NO} | {_ADDRESS}</small></div>
<h1>납품서 겸 거래명세서</h1></div>
<table class="info"><tr><th>받는 분</th><td>{escape(doc.buyer)} 귀하</td>
<th>문서번호</th><td>{escape(doc.document_no)}</td></tr>
<tr><th>납품일</th><td>{escape(doc.date)}</td>
<th>귀사 발주번호</th><td>{escape(doc.order_no)}</td></tr></table>
{_items(doc, layout)}
<table class="totals"><tr><th>공급가액</th><td>{money(doc.supply_amount)}원</td></tr>
<tr><th>부가세</th><td>{money(doc.tax_amount)}원</td></tr>
<tr class="big"><th>청구금액</th><td>{money(doc.total_amount)}원</td></tr></table>
<p class="thanks">거래해 주셔서 감사합니다.</p>"""


def _statement_d(doc: Document, layout: Layout) -> str:
    return f"""
<table class="frame"><tr><td colspan="2" class="title">거래명세표 <small>(공급받는자 보관용)</small>
</td></tr>
<tr><td>일련번호: {escape(doc.document_no)}<br>발행일: {escape(doc.date)}<br>
주문번호: {escape(doc.order_no)}</td>
<td>공급하는 자: {escape(doc.supplier)} ({BUSINESS_NO})<br>
공급받는 자: {escape(doc.buyer)} ({BUSINESS_NO})<br>주소: {_ADDRESS}</td></tr>
<tr><td colspan="2" class="mid">합계금액: <b>{money(doc.total_amount)}</b> 원정
(공급가액 {money(doc.supply_amount)} + 부가세 {money(doc.tax_amount)})</td></tr></table>
{_items(doc, layout)}
<p class="mid">위와 같이 계산합니다.</p>"""


_PREVIOUS_BALANCE = Decimal(350000)
"""이전 거래에서 남은 미수금. 이번 거래의 합계와 구분해서 읽는지 보려고 넣는다."""


def _statement_e(doc: Document, layout: Layout) -> str:
    span = len(layout.columns) - 2
    total = f"""<tr class="sum"><td colspan="{span}">계</td>
<td class="num">{money(doc.supply_amount)}</td><td class="num">{money(doc.tax_amount)}</td></tr>"""
    return f"""
<table class="head"><tr><td class="title" rowspan="2">거래명세서</td>
<th>전표번호</th><td>{escape(doc.document_no)}</td>
<th>작성일자</th><td>{escape(doc.date)}</td></tr>
<tr><th>주문번호</th><td>{escape(doc.order_no)}</td><th>쪽</th><td>1</td></tr></table>
<table class="party"><tr><th>공급받는자</th><td>{escape(doc.buyer)}</td><td>{BUSINESS_NO}</td>
<td>{_ADDRESS}</td></tr>
<tr><th>공급자</th><td>{escape(doc.supplier)}</td><td>{BUSINESS_NO}</td>
<td>{_ADDRESS}</td></tr></table>
{_items(doc, layout, _blank_rows(doc, layout, 14) + total)}
<table class="balance"><tr><th>이전 미수금</th><th>금일 합계</th><th>입금액</th>
<th>총 미수금</th></tr>
<tr><td>{money(_PREVIOUS_BALANCE)}</td><td>{money(doc.total_amount)}</td><td>0</td>
<td>{money(_PREVIOUS_BALANCE + doc.total_amount)}</td></tr></table>
<p>입금계좌: 샘플은행 000-000-000000 ({escape(doc.supplier)})
<span class="sign">인수자: ____________ (서명)</span></p>"""


LAYOUTS = {
    "order_a": Layout(
        title="발주서",
        body=_order_a,
        css="""
h1 { text-align: center; letter-spacing: 12px; font-size: 24pt; }
.info td { padding: 4px 0; }
.items { margin-top: 20px; }
.items th, .items td { border: 1px solid #333; padding: 7px; }
.items th { background: #eee; }
.totals { width: 45%; margin: 18px 0 0 auto; }
.totals th, .totals td { border: 1px solid #333; padding: 6px; }
""",
        columns=(
            Column("No", _no),
            Column("품명", _name_with_spec),
            Column("수량", _quantity, "num"),
            Column("단위", _unit),
            Column("단가", _price, "num"),
            Column("금액", _amount, "num"),
        ),
        has_spec=False,
        has_unit=True,
    ),
    "order_b": Layout(
        title="발주서",
        body=_order_b,
        css="""
.top { display: flex; justify-content: space-between; align-items: flex-start; }
h1 { font-size: 26pt; margin: 6px 0; color: #1b5e3a; }
.sign { width: 210px; } .sign th, .sign td { border: 1px solid #1b5e3a; font-size: 9pt; }
.sign td { height: 42px; }
.to { font-size: 13pt; margin: 14px 0 2px; }
.info th, .info td { border: 1px solid #1b5e3a; padding: 6px 8px; }
.info th { background: #e3f1e8; width: 15%; }
.items { margin-top: 16px; }
.items th, .items td { border: 1px solid #1b5e3a; padding: 6px; }
.items th { background: #1b5e3a; color: white; }
.sum td { background: #e3f1e8; font-weight: bold; text-align: right; }
""",
        columns=(
            Column("순번", _no, "mid"),
            Column("품목명", _name),
            Column("규격", _spec),
            Column("단위", _unit, "mid"),
            Column("수량", _quantity, "num"),
            Column("단가", _price, "num"),
            Column("공급가액", _amount, "num"),
        ),
        has_spec=True,
        has_unit=True,
    ),
    "order_c": Layout(
        title="구매발주서",
        body=_order_c,
        css="""
body { font-size: 10pt; }
h1 { font-size: 18pt; text-align: center; background: #d9d9d9; padding: 8px;
  border: 1px solid #555; margin: 0 0 10px; }
th, td { border: 1px solid #555; padding: 5px 7px; } th { background: #f2f2f2; }
.parties { display: flex; gap: 10px; }
.total { margin: 10px 0; } .big { font-size: 15pt; font-weight: bold; }
.terms { font-size: 9pt; color: #444; margin-top: 24px; }
""",
        columns=(
            Column("품목 및 규격", _name_with_spec),
            Column("발주수량", _quantity, "num"),
            Column("단가(원)", _price, "num"),
            Column("금액(원)", _amount, "num"),
            Column("비고", _empty),
        ),
        has_spec=False,
        has_unit=False,
    ),
    "order_d": Layout(
        title="PURCHASE ORDER",
        body=_order_d,
        css="""
@page { size: A4 landscape; }
body { font-family: "Batang", "Noto Serif KR", serif; }
h1 { font-size: 22pt; margin: 0; } .head { display: flex; justify-content: space-between;
  border-bottom: 4px double #000; padding-bottom: 8px; }
.line { display: flex; gap: 40px; margin: 14px 0; } .line div { flex: 1; }
.items th { border-top: 1px solid #000; border-bottom: 1px solid #000; padding: 7px; }
.items td { padding: 7px; border-bottom: 1px dotted #777; }
.totals { width: 60%; margin: 18px 0 0 auto; text-align: right; }
.totals td { padding: 4px 8px; }
""",
        columns=(
            Column("NO.", _no, "mid"),
            Column("수량", _quantity, "num"),
            Column("단위", _unit, "mid"),
            Column("품명", _name),
            Column("사양", _spec),
            Column("단가", _price, "num"),
            Column("합계액", _amount, "num"),
        ),
        has_spec=True,
        has_unit=True,
    ),
    "order_e": Layout(
        title="물품 발주 내역서",
        body=_order_e,
        css="""
body { font-size: 9.5pt; }
.bar { background: #5b3a8c; color: white; font-size: 17pt; font-weight: bold; padding: 10px 14px; }
.cols { display: flex; gap: 14px; margin: 12px 0 16px; align-items: flex-start; }
.info { flex: 3; } .totals { flex: 2; }
.info th { text-align: left; width: 80px; color: #5b3a8c; }
.info th, .info td { padding: 4px 6px; border-bottom: 1px solid #ddd6ea; }
.totals { background: #f3effa; } .totals th { text-align: left; }
.totals th, .totals td { padding: 7px 10px; } .totals td { text-align: right; }
.big { font-size: 13pt; border-top: 2px solid #5b3a8c; }
.items th { border-bottom: 2px solid #5b3a8c; padding: 6px; }
.items td { padding: 7px 6px; } .items tbody tr:nth-child(even) { background: #f7f5fb; }
.end { text-align: center; color: #777; }
.contact { border-top: 1px solid #ddd6ea; padding-top: 8px; color: #555; }
""",
        columns=(
            Column("#", _no, "mid"),
            Column("규격", _spec),
            Column("상품명", _name),
            Column("주문수량", _quantity_with_unit, "num"),
            Column("단가", _price, "num"),
            Column("금액", _amount, "num"),
        ),
        has_spec=True,
        has_unit=True,
    ),
    "statement_a": Layout(
        title="거래명세서",
        body=_statement_a,
        css="""
h1 { font-size: 20pt; border-bottom: 3px solid #1f4e79; color: #1f4e79; padding-bottom: 6px; }
.parties { display: flex; gap: 16px; }
.parties div { flex: 1; border: 1px solid #1f4e79; padding: 8px; }
.items { margin-top: 18px; }
.items th { border-top: 2px solid #1f4e79; border-bottom: 1px solid #1f4e79; padding: 7px; }
.items td { border-bottom: 1px solid #ccc; padding: 7px; }
.totals { margin-top: 16px; text-align: right; }
.note { margin-top: 24px; border: 1px dashed #888; padding: 8px; }
""",
        columns=(
            Column("품목", _name_with_spec),
            Column("단가", _price, "num"),
            Column("수량", _quantity, "num"),
            Column("공급가액", _amount, "num"),
        ),
        has_spec=False,
        has_unit=False,
    ),
    "statement_b": Layout(
        title="거래명세표",
        body=_statement_b,
        css="""
body { color: #14306b; font-size: 9.5pt; }
h1 { text-align: center; font-size: 20pt; margin: 0 0 8px; text-decoration: underline; }
.nos td { padding: 4px 0; } .parties { display: flex; }
.parties th, .parties td, .items th, .items td, .sum th, .sum td {
  border: 1px solid #14306b; padding: 5px; }
.parties th { font-weight: normal; white-space: nowrap; } .side { width: 28px; }
.items { margin-top: -1px; } .items tr { height: 28px; }
.sum { margin-top: -1px; } .sum td { text-align: right; } .sum th { white-space: nowrap; }
""",
        columns=(
            Column("번호", _no, "mid"),
            Column("품목", _name),
            Column("규격", _spec),
            Column("수량", _quantity, "num"),
            Column("단가", _price, "num"),
            Column("공급가액", _amount, "num"),
            Column("세액", _line_tax, "num"),
        ),
        has_spec=True,
        has_unit=False,
    ),
    "statement_c": Layout(
        title="납품서 겸 거래명세서",
        body=_statement_c,
        css="""
.head { display: flex; justify-content: space-between; align-items: center;
  background: #37474f; color: white; padding: 14px 18px; }
h1 { font-size: 15pt; margin: 0; } .brand { font-size: 14pt; }
.info { margin: 14px 0; } .info th { text-align: left; color: #607d8b; padding: 5px; }
.items th { background: #eceff1; padding: 9px; }
.items td { padding: 9px; border-bottom: 1px solid #eceff1; }
.totals { width: 42%; margin: 16px 0 0 auto; } .totals th { text-align: left; }
.totals td { text-align: right; } .totals th, .totals td { padding: 5px 9px; }
.big { font-size: 13pt; border-top: 2px solid #37474f; }
.thanks { margin-top: 30px; color: #607d8b; }
""",
        columns=(
            Column("품명 / 규격", _name_with_spec),
            Column("수량", _quantity, "num"),
            Column("단위", _unit, "mid"),
            Column("단가", _won(_price), "num"),
            Column("금액", _won(_amount), "num"),
        ),
        has_spec=False,
        has_unit=True,
    ),
    "statement_d": Layout(
        title="거래명세표",
        body=_statement_d,
        css="""
body { font-family: "Gulim", "Noto Sans KR", sans-serif; font-size: 9pt; }
.frame { border: 3px double #000; } .frame td { border: 1px solid #000; padding: 7px; }
.title { text-align: center; font-size: 16pt; font-weight: bold; }
.title small { font-size: 9pt; font-weight: normal; }
.items { margin-top: 8px; border: 3px double #000; }
.items th, .items td { border: 1px solid #000; padding: 4px 6px; }
""",
        columns=(
            Column("금액", _amount, "num"),
            Column("단가", _price, "num"),
            Column("단위", _unit, "mid"),
            Column("수량", _quantity, "num"),
            Column("규격", _spec),
            Column("품명", _name),
        ),
        has_spec=True,
        has_unit=True,
    ),
    "statement_e": Layout(
        title="거래명세서",
        body=_statement_e,
        css="""
@page { size: A4; margin: 12mm; }
body { font-family: "Dotum", "Noto Sans KR", sans-serif; font-size: 8.5pt; }
table { width: calc(100% - 2px); }
th { font-weight: normal; background: #f0f0f0; }
th, td { border: 1px solid #8a1c1c; padding: 4px 5px; }
.title { font-size: 17pt; text-align: center; color: #8a1c1c; width: 34%; }
.party { margin: 6px 0; } .party th { width: 80px; }
.items th { color: #8a1c1c; } .sum td { background: #f0f0f0; text-align: right; }
.balance { margin-top: 6px; } .balance td { text-align: right; }
.sign { float: right; }
""",
        columns=(
            Column("품목(규격)", _name_with_spec),
            Column("단위", _unit, "mid"),
            Column("수량", _quantity, "num"),
            Column("단가", _price, "num"),
            Column("공급가액", _amount, "num"),
            Column("부가세", _line_tax, "num"),
        ),
        has_spec=False,
        has_unit=True,
    ),
}
