"""대조와 서류를 지운다. 되돌릴 수 없다."""

from sqlalchemy import delete, or_, select, update
from sqlalchemy.orm import Session

from app.db.models import (
    Document,
    DocumentLine,
    DocumentStatus,
    ExtractionRun,
    Reconciliation,
    ReconciliationLine,
    ReconciliationStatus,
    Review,
)
from app.services.errors import ConflictError, NotFoundError


def delete_reconciliation(session: Session, reconciliation_id: int) -> None:
    """대조 결과와 처리 기록을 지운다. 서류는 남아 다시 대조할 수 있다."""
    found = session.get(Reconciliation, reconciliation_id, with_for_update=True)
    if found is None:
        raise NotFoundError("대조가 없습니다")
    if found.status is ReconciliationStatus.PROCESSING:
        raise ConflictError("비교가 끝난 뒤에 삭제해 주세요")
    lines = select(ReconciliationLine.id).where(
        ReconciliationLine.reconciliation_id == reconciliation_id
    )
    session.execute(delete(Review).where(Review.reconciliation_line_id.in_(lines)))
    session.execute(
        delete(ReconciliationLine).where(ReconciliationLine.reconciliation_id == reconciliation_id)
    )
    session.execute(delete(Reconciliation).where(Reconciliation.id == reconciliation_id))


def delete_document(session: Session, document_id: int) -> str:
    """서류와 읽은 값을 지우고, 커밋한 뒤에 지워야 할 파일의 이름을 돌려준다."""
    document = session.get(Document, document_id, with_for_update=True)
    if document is None:
        raise NotFoundError("서류가 없습니다")
    if document.status is DocumentStatus.PROCESSING:
        raise ConflictError("서류를 다 읽은 뒤에 삭제해 주세요")
    used = session.scalar(
        select(Reconciliation.id)
        .where(
            or_(Reconciliation.order_id == document_id, Reconciliation.statement_id == document_id)
        )
        .limit(1)
    )
    if used is not None:
        raise ConflictError("대조에 쓴 서류입니다. 대조를 먼저 삭제해 주세요")
    # 지우고 다시 올려 하루 요금 한도를 피하지 못하도록 쓴 토큰 수는 남긴다
    session.execute(
        update(ExtractionRun)
        .where(ExtractionRun.document_id == document_id)
        .values(document_id=None, response=None)
    )
    session.execute(delete(DocumentLine).where(DocumentLine.document_id == document_id))
    stored = document.stored_name
    session.execute(delete(Document).where(Document.id == document_id))
    return stored
