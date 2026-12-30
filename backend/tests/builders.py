"""테스트용 문서를 짧게 만든다."""

from typing import Any

from app.core.schema import ExtractedDocument, RawDocument, to_extracted

ORDER = "purchase_order"
STATEMENT = "delivery_statement"


def row(
    name: str | None,
    quantity: str | None = "10",
    unit_price: str | None = "100",
    *,
    amount: str | None = "계산",
    unit: str | None = None,
    spec: str | None = None,
) -> dict[str, Any]:
    if amount == "계산":
        both = quantity is not None and unit_price is not None
        amount = str(int(quantity or 0) * int(unit_price or 0)) if both else None
    return {
        "page": 1,
        "line_no": 1,
        "item_name": name,
        "spec": spec,
        "quantity": quantity,
        "unit": unit,
        "unit_price": unit_price,
        "amount": amount,
    }


def document(doc_type: str, *rows: dict[str, Any], **totals: str | None) -> ExtractedDocument:
    """합계는 따로 주지 않으면 행의 금액에 맞춰 채운다."""
    supply = sum(int(item["amount"] or 0) for item in rows)
    values: dict[str, Any] = {
        "doc_type": doc_type,
        "document_no": None,
        "order_no": None,
        "date": None,
        "supplier": None,
        "buyer": None,
        "supply_amount": str(supply),
        "tax_amount": str(supply // 10),
        "total_amount": str(supply + supply // 10),
        "lines": rows,
    }
    return to_extracted(RawDocument.model_validate(values | totals))
