"""추출 스키마. AI가 읽은 원문(Raw*)과 코드가 변환한 값(Extracted*)을 따로 보관한다."""

from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from app.core.parsing import parse_decimal


class DocumentType(StrEnum):
    PURCHASE_ORDER = "purchase_order"
    DELIVERY_STATEMENT = "delivery_statement"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RawLine(_Model):
    """품목 행 원문. 기본값이 없으므로 보이지 않는 값도 null로 명시해야 한다."""

    page: int = Field(ge=1, description="행이 있는 쪽 번호. 1부터 센다")
    line_no: int = Field(ge=1, description="문서 전체에서 몇 번째 품목 행인지. 1부터 센다")
    item_name: str | None = Field(description="품목명 원문")
    spec: str | None = Field(description="규격 열의 원문. 규격 열이 없으면 null")
    quantity: str | None = Field(description="수량 원문")
    unit: str | None = Field(description="단위 원문. 문서에 적혀 있지 않으면 null")
    unit_price: str | None = Field(description="단가 원문")
    amount: str | None = Field(description="세액을 뺀 품목 금액 원문")


class RawDocument(_Model):
    doc_type: DocumentType = Field(
        description="발주서는 purchase_order, 거래명세서는 delivery_statement"
    )
    document_no: str | None = Field(description="문서번호 원문. 발주서는 발주번호")
    order_no: str | None = Field(description="발주번호 원문")
    date: str | None = Field(description="문서 날짜 원문")
    supplier: str | None = Field(description="물건을 파는 회사 이름")
    buyer: str | None = Field(description="물건을 사는 회사 이름")
    supply_amount: str | None = Field(description="공급가액 원문")
    tax_amount: str | None = Field(description="세액 또는 부가세 원문")
    total_amount: str | None = Field(description="합계 원문")
    lines: tuple[RawLine, ...]


class ExtractedLine(_Model):
    raw: RawLine
    quantity: Decimal | None
    unit_price: Decimal | None
    amount: Decimal | None


class ExtractedDocument(_Model):
    raw: RawDocument
    supply_amount: Decimal | None
    tax_amount: Decimal | None
    total_amount: Decimal | None
    lines: tuple[ExtractedLine, ...]


def to_extracted(raw: RawDocument) -> ExtractedDocument:
    """원문은 그대로 두고 숫자만 변환한다. 변환할 수 없으면 NumberFormatError를 낸다."""
    return ExtractedDocument(
        raw=raw,
        supply_amount=parse_decimal(raw.supply_amount),
        tax_amount=parse_decimal(raw.tax_amount),
        total_amount=parse_decimal(raw.total_amount),
        lines=tuple(
            ExtractedLine(
                raw=line,
                quantity=parse_decimal(line.quantity),
                unit_price=parse_decimal(line.unit_price),
                amount=parse_decimal(line.amount),
            )
            for line in raw.lines
        ),
    )
