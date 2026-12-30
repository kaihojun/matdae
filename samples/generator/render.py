"""거래 데이터를 정답 형식으로 바꾼다."""

from dataclasses import asdict
from decimal import Decimal
from typing import Any

from data import Document, SampleSet
from layouts import LAYOUTS


def _number(value: Decimal) -> str:
    return format(value.normalize(), "f")


def _document_label(doc: Document) -> dict[str, Any]:
    """문서에 보이는 대로 적는다. 양식에 없는 열의 값은 null이 된다."""
    layout = LAYOUTS[doc.layout]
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
                "page": doc.page_of(number),
                "line_no": number,
                "item_name": layout.item_text(line),
                "spec": line.spec if layout.has_spec else None,
                "quantity": _number(line.quantity),
                "unit": line.unit if layout.has_unit else None,
                "unit_price": _number(line.unit_price),
                "amount": _number(line.amount),
            }
            for number, line in enumerate(doc.lines, start=1)
        ],
    }


def to_labels(sample: SampleSet) -> dict[str, Any]:
    """정답 파일 내용. 숫자는 부동소수점 오차를 피하려고 문자열로 적는다."""
    kind = {} if sample.kind is None else {"type": sample.kind}
    errors = {} if sample.kind is None else {"errors": [asdict(e) for e in sample.errors]}
    return (
        kind
        | {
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
        | errors
    )
