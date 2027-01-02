"""DB 표. AI가 읽은 값은 덮어쓰지 않고, 담당자가 고친 값은 corrected_ 열에 따로 둔다.

금액과 수량은 자릿수를 정하지 않은 NUMERIC이라 반올림되지 않고 Decimal로 돌아온다.
"""

from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Double,
    Enum,
    ForeignKey,
    MetaData,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.core.reconcile import ResultCode
from app.core.schema import DocumentType
from app.core.validation import Check


class DocumentStatus(StrEnum):
    PROCESSING = "PROCESSING"
    EXTRACTED = "EXTRACTED"
    FAILED = "FAILED"


class ReconciliationStatus(StrEnum):
    WAITING = "WAITING"
    """발주서만 있고 거래명세서를 기다림."""
    PROCESSING = "PROCESSING"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    MATCHED = "MATCHED"
    """모두 일치, 담당자 확인 전."""
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class LineKind(StrEnum):
    RESULT = "RESULT"
    """품목 행의 대조 결과."""
    CANDIDATE = "CANDIDATE"
    """같은 품목인지 담당자가 정해야 하는 쌍."""
    DOCUMENT = "DOCUMENT"
    """합계처럼 문서 전체의 계산이 맞지 않음."""


class LinkedBy(StrEnum):
    AUTO = "AUTO"
    MANUAL = "MANUAL"


class ReviewAction(StrEnum):
    APPROVE = "APPROVE"
    CORRECT = "CORRECT"
    INQUIRE = "INQUIRE"
    LINK = "LINK"
    """두 행을 같은 품목으로 연결."""
    REJECT = "REJECT"
    """후보가 서로 다른 품목이라고 정함."""


class UsageKind(StrEnum):
    READ = "READ"
    """서류 한 장 읽기."""
    MEANING = "MEANING"
    """품목명을 임베딩으로 견주기."""


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map = {
        Decimal: Numeric(),
        str: Text(),
        float: Double(),
        datetime: DateTime(timezone=True),
        dict[str, Any]: JSONB(none_as_null=True),
        list[str]: ARRAY(Text()),
    }


def _choice(values: type[StrEnum], name: str, constraint: bool = True) -> Enum:
    """정해진 값만 넣을 수 있는 글자 열. 값을 늘리기 쉽도록 PostgreSQL의 ENUM은 쓰지 않는다."""
    return Enum(
        values,
        name=name,
        native_enum=False,
        create_constraint=constraint,
        length=30,
        values_callable=lambda members: [member.value for member in members],
    )


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    owner: Mapped[str | None] = mapped_column(String(64), index=True)
    """올린 브라우저의 표시. 나누기 전에 올린 서류는 비어 있어 아무에게도 보이지 않는다."""
    doc_type: Mapped[DocumentType] = mapped_column(_choice(DocumentType, "doc_type"))
    status: Mapped[DocumentStatus] = mapped_column(_choice(DocumentStatus, "status"))
    error: Mapped[str | None]
    """실패한 이유. 담당자에게 보여준다."""
    original_name: Mapped[str]
    """올린 파일의 이름. 저장 경로에는 쓰지 않는다."""
    stored_name: Mapped[str] = mapped_column(unique=True)
    """임의로 만든 저장 이름."""
    content_type: Mapped[str] = mapped_column(String(50))
    document_no: Mapped[str | None]
    order_no: Mapped[str | None] = mapped_column(index=True)
    document_date: Mapped[str | None]
    """문서에 적힌 날짜 원문."""
    supplier: Mapped[str | None]
    buyer: Mapped[str | None]
    supply_amount: Mapped[Decimal | None]
    tax_amount: Mapped[Decimal | None]
    total_amount: Mapped[Decimal | None]
    corrected_supply_amount: Mapped[Decimal | None]
    corrected_tax_amount: Mapped[Decimal | None]
    corrected_total_amount: Mapped[Decimal | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    lines: Mapped[list["DocumentLine"]] = relationship(
        back_populates="document", order_by="DocumentLine.position"
    )
    runs: Mapped[list["ExtractionRun"]] = relationship(
        back_populates="document", order_by="ExtractionRun.id"
    )


class DocumentLine(Base):
    __tablename__ = "document_lines"
    __table_args__ = (
        UniqueConstraint("document_id", "position"),
        CheckConstraint("position >= 1", name="position"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id"))
    position: Mapped[int]
    """문서에서 몇 번째 품목 행인지. 1부터 세며 대조 결과의 행 번호와 같다."""
    page: Mapped[int]
    line_no: Mapped[int]
    """AI가 읽은 행 번호."""
    item_name: Mapped[str | None]
    spec: Mapped[str | None]
    quantity: Mapped[Decimal | None]
    unit: Mapped[str | None]
    unit_price: Mapped[Decimal | None]
    amount: Mapped[Decimal | None]
    corrected_item_name: Mapped[str | None]
    corrected_spec: Mapped[str | None]
    corrected_quantity: Mapped[Decimal | None]
    corrected_unit: Mapped[str | None]
    corrected_unit_price: Mapped[Decimal | None]
    corrected_amount: Mapped[Decimal | None]

    document: Mapped[Document] = relationship(back_populates="lines")


class ExtractionRun(Base):
    """AI를 한 번 호출한 기록. 실패한 호출도 남긴다."""

    __tablename__ = "extraction_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id"), index=True)
    """지운 서류의 기록이면 비어 있다. 하루 요금을 세는 데 필요해 기록은 남긴다."""
    model: Mapped[str]
    prompt_version: Mapped[str] = mapped_column(String(20))
    response: Mapped[dict[str, Any] | None]
    """AI의 원본 응답."""
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    seconds: Mapped[float]
    error: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    document: Mapped[Document | None] = relationship(back_populates="runs")


class UsageEvent(Base):
    """실제 AI를 쓰기 전에 남기는 기록. 하루 한도를 셀 때 쓴다."""

    __tablename__ = "usage_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[UsageKind] = mapped_column(_choice(UsageKind, "kind"))
    visitor: Mapped[str | None] = mapped_column(String(64))
    """방문자의 주소를 알아볼 수 없게 바꾼 값. 하루가 지나면 지운다."""
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)


class Reconciliation(Base):
    __tablename__ = "reconciliations"
    __table_args__ = (
        UniqueConstraint("order_id", "statement_id"),
        CheckConstraint("(statement_id IS NULL) = (status = 'WAITING')", name="waiting"),
        CheckConstraint("(completed_at IS NOT NULL) = (status = 'COMPLETED')", name="completed"),
        CheckConstraint("order_id <> statement_id", name="two_documents"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("documents.id"))
    statement_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id"), index=True)
    status: Mapped[ReconciliationStatus] = mapped_column(_choice(ReconciliationStatus, "status"))
    error: Mapped[str | None]
    rules_version: Mapped[str | None] = mapped_column(String(20))
    embedding_error: Mapped[str | None]
    """임베딩을 쓰지 못해 규칙으로만 연결했다면 그 이유."""
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    completed_at: Mapped[datetime | None]
    notified_at: Mapped[datetime | None]
    """Slack으로 알린 시각. 같은 대조를 두 번 알리지 않는다."""

    order: Mapped[Document] = relationship(foreign_keys=[order_id])
    statement: Mapped[Document | None] = relationship(foreign_keys=[statement_id])
    lines: Mapped[list["ReconciliationLine"]] = relationship(
        back_populates="reconciliation", order_by="ReconciliationLine.id"
    )


_CODES = ", ".join(f"'{code.value}'" for code in ResultCode)


class ReconciliationLine(Base):
    __tablename__ = "reconciliation_lines"
    __table_args__ = (
        CheckConstraint(
            "CASE kind"
            " WHEN 'RESULT' THEN document_id IS NULL AND"
            " (order_line_id IS NOT NULL OR statement_line_id IS NOT NULL)"
            " WHEN 'CANDIDATE' THEN document_id IS NULL AND"
            " order_line_id IS NOT NULL AND statement_line_id IS NOT NULL"
            " ELSE document_id IS NOT NULL AND"
            " order_line_id IS NULL AND statement_line_id IS NULL END",
            name="target",
        ),
        CheckConstraint(f"codes <@ ARRAY[{_CODES}]::varchar[]", name="codes"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    reconciliation_id: Mapped[int] = mapped_column(ForeignKey("reconciliations.id"), index=True)
    kind: Mapped[LineKind] = mapped_column(_choice(LineKind, "kind"))
    order_line_id: Mapped[int | None] = mapped_column(ForeignKey("document_lines.id"))
    statement_line_id: Mapped[int | None] = mapped_column(ForeignKey("document_lines.id"))
    document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id"))
    """문서 전체의 계산일 때 그 문서."""
    codes: Mapped[list[ResultCode]] = mapped_column(
        ARRAY(_choice(ResultCode, "code", constraint=False))
    )
    unchecked: Mapped[list[str]] = mapped_column(server_default="{}")
    """값이 없어 비교하지 못한 항목."""
    similarity: Mapped[float | None]
    linked_by: Mapped[LinkedBy | None] = mapped_column(_choice(LinkedBy, "linked_by"))
    quantity_diff: Mapped[Decimal | None]
    unit_price_diff: Mapped[Decimal | None]
    amount_check: Mapped[Check | None] = mapped_column(_choice(Check, "amount_check"))
    """맞지 않은 계산."""
    expected: Mapped[Decimal | None]
    actual: Mapped[Decimal | None]
    superseded_at: Mapped[datetime | None]
    """다시 대조해 새 결과로 바뀐 시각. 처리 기록이 남도록 지난 결과를 지우지 않는다."""

    reconciliation: Mapped[Reconciliation] = relationship(back_populates="lines")
    order_line: Mapped[DocumentLine | None] = relationship(foreign_keys=[order_line_id])
    statement_line: Mapped[DocumentLine | None] = relationship(foreign_keys=[statement_line_id])
    reviews: Mapped[list["Review"]] = relationship(back_populates="line", order_by="Review.id")


class Review(Base):
    __tablename__ = "reviews"

    id: Mapped[int] = mapped_column(primary_key=True)
    reconciliation_line_id: Mapped[int] = mapped_column(
        ForeignKey("reconciliation_lines.id"), index=True
    )
    action: Mapped[ReviewAction] = mapped_column(_choice(ReviewAction, "action"))
    reason: Mapped[str | None]
    before: Mapped[dict[str, Any] | None]
    after: Mapped[dict[str, Any] | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    line: Mapped[ReconciliationLine] = relationship(back_populates="reviews")
