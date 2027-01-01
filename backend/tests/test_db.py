"""실제 PostgreSQL로 표와 제약을 확인한다."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from conftest import migrate
from sqlalchemy import Engine, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.reconcile import ResultCode
from app.core.schema import DocumentType
from app.db.models import (
    Base,
    Document,
    DocumentLine,
    DocumentStatus,
    ExtractionRun,
    LineKind,
    LinkedBy,
    Reconciliation,
    ReconciliationLine,
    ReconciliationStatus,
    Review,
    ReviewAction,
)

TABLES = {
    "documents",
    "document_lines",
    "extraction_runs",
    "reconciliations",
    "reconciliation_lines",
    "reviews",
    "usage_events",
}


def document(name: str, doc_type: DocumentType = DocumentType.PURCHASE_ORDER) -> Document:
    return Document(
        doc_type=doc_type,
        status=DocumentStatus.EXTRACTED,
        original_name=f"{name}.pdf",
        stored_name=name,
        content_type="application/pdf",
        lines=[DocumentLine(position=1, page=1, line_no=1, item_name="볼트 M8×30")],
    )


@pytest.fixture
def pair(db: Session) -> Reconciliation:
    result = Reconciliation(
        order=document("order"),
        statement=document("statement", DocumentType.DELIVERY_STATEMENT),
        status=ReconciliationStatus.NEEDS_REVIEW,
    )
    db.add(result)
    db.flush()
    return result


def test_migration_matches_models(engine: Engine) -> None:
    with engine.connect() as connection:
        assert set(inspect(connection).get_table_names()) == TABLES | {"alembic_version"}
        assert compare_metadata(MigrationContext.configure(connection), Base.metadata) == []


def test_migration_can_be_undone(engine: Engine) -> None:
    with engine.connect() as connection:
        migrate(connection, "base", down=True)
        assert set(inspect(connection).get_table_names()) == {"alembic_version"}
        connection.rollback()
        migrate(connection, "head")
        assert set(inspect(connection).get_table_names()) >= TABLES


@pytest.mark.parametrize("value", ["0.1", "1234567890123456.789", "-3", "100.50"])
def test_numbers_are_exact_decimals(db: Session, value: str) -> None:
    order = document("order")
    order.lines[0].quantity = order.total_amount = Decimal(value)
    db.add(order)
    db.flush()
    db.expire_all()
    for saved in (order.lines[0].quantity, order.total_amount):
        assert isinstance(saved, Decimal) and str(saved) == value


def test_correction_keeps_what_ai_read(db: Session) -> None:
    order = document("order")
    order.total_amount = Decimal(1818500)
    db.add(order)
    db.flush()
    order.corrected_total_amount = Decimal(1468500)
    db.flush()
    db.expire_all()
    assert (order.total_amount, order.corrected_total_amount) == (1818500, 1468500)


def test_failed_call_is_recorded(db: Session) -> None:
    order = document("order")
    order.runs = [
        ExtractionRun(model="m", prompt_version="v3", seconds=0.5, error="HTTP 503"),
        ExtractionRun(model="m", prompt_version="v3", seconds=2.2, response={"글": ["수량"]}),
    ]
    db.add(order)
    db.flush()
    db.expire_all()
    assert [(run.error, run.response) for run in order.runs] == [
        ("HTTP 503", None),
        (None, {"글": ["수량"]}),
    ]
    # 응답이 없으면 JSON의 null이 아니라 빈 값이다
    count = text("SELECT count(*) FROM extraction_runs WHERE response IS NULL")
    assert db.scalar(count) == 1


def test_review_survives_new_result(db: Session, pair: Reconciliation) -> None:
    assert pair.statement is not None
    order_line, statement_line = pair.order.lines[0], pair.statement.lines[0]
    old = ReconciliationLine(
        reconciliation=pair,
        kind=LineKind.CANDIDATE,
        order_line=order_line,
        statement_line=statement_line,
        codes=[],
        similarity=0.948,
        reviews=[Review(action=ReviewAction.LINK, reason="같은 품목", after={"linked": True})],
    )
    db.add(old)
    db.flush()
    old.superseded_at = datetime.now(UTC)
    new = ReconciliationLine(
        reconciliation=pair,
        kind=LineKind.RESULT,
        order_line=order_line,
        statement_line=statement_line,
        codes=[ResultCode.QTY_DIFF, ResultCode.PRICE_DIFF],
        linked_by=LinkedBy.MANUAL,
        quantity_diff=Decimal("-10"),
    )
    db.add(new)
    db.flush()
    db.expire_all()
    current = select(ReconciliationLine).where(ReconciliationLine.superseded_at.is_(None))
    assert db.scalars(current).all() == [new]
    assert new.codes == [ResultCode.QTY_DIFF, ResultCode.PRICE_DIFF] and new.unchecked == []
    assert [review.action for review in old.reviews] == [ReviewAction.LINK]


@pytest.mark.parametrize(
    ("statement", "constraint"),
    [
        ("UPDATE documents SET status = 'DONE'", "ck_documents_status"),
        ("UPDATE documents SET stored_name = 'same'", "uq_documents_stored_name"),
        ("UPDATE document_lines SET position = 0", "ck_document_lines_position"),
        ("UPDATE reconciliations SET statement_id = NULL", "ck_reconciliations_waiting"),
        ("UPDATE reconciliations SET status = 'WAITING'", "ck_reconciliations_waiting"),
        ("UPDATE reconciliations SET status = 'COMPLETED'", "ck_reconciliations_completed"),
        ("UPDATE reconciliations SET statement_id = order_id", "ck_reconciliations_two_documents"),
        ("DELETE FROM documents", "fk_"),
    ],
)
def test_wrong_state_is_rejected(
    db: Session, pair: Reconciliation, statement: str, constraint: str
) -> None:
    with pytest.raises(IntegrityError, match=constraint):
        db.execute(text(statement))


@pytest.mark.parametrize(
    ("kind", "values", "constraint"),
    [
        ("RESULT", {}, "target"),
        ("CANDIDATE", {"order_line_id": True}, "target"),
        ("DOCUMENT", {"order_line_id": True}, "target"),
        ("RESULT", {"order_line_id": True, "codes": "{WRONG}"}, "codes"),
    ],
)
def test_wrong_line_is_rejected(
    db: Session, pair: Reconciliation, kind: str, values: dict[str, Any], constraint: str
) -> None:
    with pytest.raises(IntegrityError, match=f"ck_reconciliation_lines_{constraint}"):
        db.execute(
            text(
                "INSERT INTO reconciliation_lines (reconciliation_id, kind, order_line_id, codes)"
                " VALUES (:id, :kind, :line, CAST(:codes AS varchar[]))"
            ),
            {
                "id": pair.id,
                "kind": kind,
                "line": pair.order.lines[0].id if values.get("order_line_id") else None,
                "codes": values.get("codes", "{}"),
            },
        )
