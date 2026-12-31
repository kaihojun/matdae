"""API가 주고받는 형식. 금액과 수량은 정확하도록 JSON에서도 글자로 보낸다."""

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict

from app.config import AiMode
from app.core.schema import DocumentType
from app.db.models import DocumentStatus


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class LineOut(_Out):
    id: int
    position: int
    page: int
    item_name: str | None
    spec: str | None
    quantity: Decimal | None
    unit: str | None
    unit_price: Decimal | None
    amount: Decimal | None
    corrected_item_name: str | None
    corrected_spec: str | None
    corrected_quantity: Decimal | None
    corrected_unit: str | None
    corrected_unit_price: Decimal | None
    corrected_amount: Decimal | None


class RunOut(_Out):
    """AI를 한 번 호출한 기록. 원본 응답은 DB에만 둔다."""

    model: str
    prompt_version: str
    input_tokens: int | None
    output_tokens: int | None
    seconds: float
    error: str | None
    created_at: datetime


class DocumentOut(_Out):
    id: int
    doc_type: DocumentType
    status: DocumentStatus
    error: str | None
    original_name: str
    content_type: str
    document_no: str | None
    order_no: str | None
    document_date: str | None
    supplier: str | None
    buyer: str | None
    supply_amount: Decimal | None
    tax_amount: Decimal | None
    total_amount: Decimal | None
    corrected_supply_amount: Decimal | None
    corrected_tax_amount: Decimal | None
    corrected_total_amount: Decimal | None
    created_at: datetime
    lines: list[LineOut]
    runs: list[RunOut]


class HealthOut(BaseModel):
    ai_mode: AiMode
