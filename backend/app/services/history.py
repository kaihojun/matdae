"""담당자의 처리 기록을 시간순으로 모은다. 다시 비교해 바뀐 지난 결과의 기록도 포함한다."""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.names import FIELD_NAMES
from app.db.models import (
    Document,
    DocumentLine,
    Reconciliation,
    ReconciliationLine,
    Review,
    ReviewAction,
)


@dataclass(frozen=True)
class Change:
    field: str
    before: str | None
    after: str | None


@dataclass(frozen=True)
class Entry:
    created_at: datetime
    action: ReviewAction
    reason: str | None
    order_line: DocumentLine | None
    statement_line: DocumentLine | None
    document: Document | None
    """값을 고친 서류. 문서 전체의 계산을 처리했을 때도 그 서류."""
    changes: tuple[Change, ...]


def read_history(session: Session, found: Reconciliation) -> list[Entry]:
    documents = {document.id: document for document in (found.order, found.statement) if document}
    lines = {line.id: line for document in documents.values() for line in document.lines}
    entries: list[Entry] = []
    seen: set[tuple[datetime, str]] = set()
    for review, result in session.execute(
        select(Review, ReconciliationLine)
        .join(Review.line)
        .where(ReconciliationLine.reconciliation_id == found.id)
        .order_by(Review.id)
    ):
        before, after = review.before or {}, review.after or {}
        if review.action is ReviewAction.CORRECT:
            # 후보가 여러 개인 행을 고치면 후보마다 기록되므로 한 번만 보여준다
            key = (review.created_at, repr(sorted(after.items())))
            if key in seen:
                continue
            seen.add(key)
        # 직접 연결은 상대가 없던 행에 기록되므로 연결한 두 행을 따로 적어 둔 값에서 찾는다
        order_id = after.get("order_line_id", result.order_line_id)
        statement_id = after.get("statement_line_id", result.statement_line_id)
        corrected = lines.get(after.get("document_line_id", 0))
        document_id = corrected.document_id if corrected else result.document_id
        entries.append(
            Entry(
                created_at=review.created_at,
                action=review.action,
                reason=review.reason,
                order_line=lines.get(order_id or 0),
                statement_line=lines.get(statement_id or 0),
                document=documents.get(document_id or 0),
                changes=tuple(
                    Change(name, before.get(name), after[name])
                    for name in FIELD_NAMES
                    if name in after
                ),
            )
        )
    return entries
