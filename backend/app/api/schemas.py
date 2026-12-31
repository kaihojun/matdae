"""API가 주고받는 형식. 금액과 수량은 정확하도록 JSON에서도 글자로 보낸다."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

from app.config import AiMode
from app.core.parsing import parse_decimal
from app.core.reconcile import ResultCode
from app.core.schema import DocumentType
from app.core.validation import Check
from app.db.models import (
    DocumentStatus,
    LineKind,
    LinkedBy,
    ReconciliationStatus,
    ReviewAction,
)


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


def _exact_number(value: object) -> object:
    """소수는 JSON 숫자로 받으면 값이 달라질 수 있어 글자로만 받는다."""
    if isinstance(value, bool | float):
        raise ValueError('숫자는 "1500.5"처럼 글자로 보내 주세요')
    if isinstance(value, str):
        number = parse_decimal(value)
        if number is None:
            raise ValueError("빈 값입니다")
        return number
    return value


Number = Annotated[Decimal, BeforeValidator(_exact_number)]
Text = Annotated[str, Field(min_length=1, max_length=500, pattern=r"^[^\x00]*[^\s\x00][^\x00]*$")]
Reason = Annotated[str, Field(max_length=1000, pattern=r"^[^\x00]*$")]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Correction(_In):
    """보낸 값만 고친다. null을 보내면 고친 값을 지우고 AI가 읽은 값으로 돌아간다."""

    reason: Reason | None = None

    @model_validator(mode="after")
    def _has_value(self) -> Self:
        if not self.values():
            raise ValueError("고칠 값이 없습니다")
        return self

    def values(self) -> dict[str, Any]:
        return self.model_dump(exclude_unset=True, exclude={"reason"})


class LineCorrection(_Correction):
    item_name: Text | None = None
    spec: Text | None = None
    quantity: Number | None = None
    unit: Text | None = None
    unit_price: Number | None = None
    amount: Number | None = None


class DocumentCorrection(_Correction):
    supply_amount: Number | None = None
    tax_amount: Number | None = None
    total_amount: Number | None = None


class ReconciliationIn(_In):
    order_id: int
    statement_id: int | None = None
    """없으면 거래명세서를 기다린다."""


class ReviewIn(_In):
    action: Literal[
        ReviewAction.APPROVE, ReviewAction.INQUIRE, ReviewAction.LINK, ReviewAction.REJECT
    ]
    reason: Reason | None = None


class LinkIn(_In):
    order_line_id: int
    statement_line_id: int
    reason: Reason | None = None


class ReviewOut(_Out):
    id: int
    action: ReviewAction
    reason: str | None
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    created_at: datetime


class ResultOut(_Out):
    id: int
    kind: LineKind
    needs_action: bool
    codes: list[ResultCode]
    unchecked: list[str]
    order_line: LineOut | None
    statement_line: LineOut | None
    quantity_diff: Decimal | None
    unit_price_diff: Decimal | None
    similarity: float | None
    linked_by: LinkedBy | None
    document_id: int | None
    amount_check: Check | None
    expected: Decimal | None
    actual: Decimal | None
    reviews: list[ReviewOut]


class ChangeOut(_Out):
    field: str
    before: str | None
    after: str | None


class HistoryOut(_Out):
    """담당자가 한 번 처리한 기록. 고친 값은 changes에 있다."""

    created_at: datetime
    action: ReviewAction
    reason: str | None
    order_line: LineOut | None
    statement_line: LineOut | None
    document_id: int | None
    changes: list[ChangeOut]


class DocumentSummary(_Out):
    id: int
    doc_type: DocumentType
    status: DocumentStatus
    error: str | None
    created_at: datetime
    original_name: str
    document_no: str | None
    order_no: str | None
    document_date: str | None
    supplier: str | None
    buyer: str | None


class ReconciliationSummary(_Out):
    id: int
    status: ReconciliationStatus
    remaining: int
    """처리하지 않은 항목 수. 0이어야 완료할 수 있다."""
    error: str | None
    embedding_error: str | None
    order: DocumentSummary
    statement: DocumentSummary | None
    created_at: datetime
    completed_at: datetime | None


class ReconciliationOut(ReconciliationSummary):
    rules_version: str | None
    lines: list[ResultOut]


class HealthOut(BaseModel):
    ai_mode: AiMode
