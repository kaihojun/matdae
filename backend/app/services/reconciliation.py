"""대조의 흐름. 만들기, 비교, 담당자의 처리와 수정, 완료."""

import logging
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.core.matching import RULES_VERSION, Decisions
from app.core.reconcile import LineResult, ResultCode, reconcile
from app.core.schema import (
    DocumentType,
    ExtractedDocument,
    ExtractedLine,
    RawDocument,
    RawLine,
)
from app.core.validation import Check, Validation
from app.db.models import (
    Document,
    DocumentLine,
    DocumentStatus,
    LineKind,
    LinkedBy,
    Reconciliation,
    ReconciliationLine,
    ReconciliationStatus,
    Review,
    ReviewAction,
)
from app.services.errors import ConflictError, NotFoundError, UnfinishedError
from app.services.meaning import Meaning
from app.services.slack import Slack, SlackError

logger = logging.getLogger(__name__)

STOPPED = "비교하는 중에 서버가 꺼졌습니다. 다시 시도해 주세요"
UNEXPECTED = "서류를 비교하지 못했습니다. 다시 시도해 주세요"
OPEN = (ReconciliationStatus.NEEDS_REVIEW, ReconciliationStatus.MATCHED)
HANDLED = (ReviewAction.APPROVE, ReviewAction.INQUIRE)


@dataclass(frozen=True)
class Reconciler:
    """백그라운드에서 두 서류를 비교한다."""

    sessions: sessionmaker[Session]
    meaning: Meaning
    slack: Slack | None = None
    """없으면 알리지 않는다."""

    def run(self, reconciliation_id: int) -> None:
        try:
            with self.sessions.begin() as session:
                found = _lock(session, reconciliation_id)
                if found.status is ReconciliationStatus.PROCESSING:
                    compare(session, found, self.meaning)
        except Exception:
            logger.exception("대조 %s 처리 실패", reconciliation_id)
            with self.sessions.begin() as session:
                found = _lock(session, reconciliation_id)
                found.status, found.error = ReconciliationStatus.FAILED, UNEXPECTED
        else:
            self._notify(reconciliation_id)

    def _notify(self, reconciliation_id: int) -> None:
        """결과를 저장한 뒤에 부른다. 실패해도 대조에는 영향을 주지 않는다."""
        if self.slack is None:
            return
        try:
            with self.sessions() as session:
                found = session.get_one(Reconciliation, reconciliation_id)
                if found.status is not ReconciliationStatus.NEEDS_REVIEW or found.notified_at:
                    return
                remaining = sum(needs_action(line) for line in _current(session, found))
            # Slack을 기다리는 동안 DB 연결을 잡고 있지 않는다
            self.slack.notify(reconciliation_id, remaining)
            with self.sessions.begin() as session:
                session.execute(
                    update(Reconciliation)
                    .where(Reconciliation.id == reconciliation_id)
                    .values(notified_at=datetime.now(UTC))
                )
        except SlackError as error:
            logger.warning("대조 %s를 Slack으로 알리지 못했습니다: %s", reconciliation_id, error)
        except Exception as error:
            # 오류의 내용에 Webhook 주소가 섞일 수 있어 종류만 남긴다
            name = type(error).__name__
            logger.error("대조 %s의 Slack 알림을 처리하지 못했습니다: %s", reconciliation_id, name)


# 만들기와 상태


def create(session: Session, owner: str, order_id: int, statement_id: int | None) -> Reconciliation:
    """owner가 올린 서류로 대조를 만든다. 거래명세서를 기다리던 대조가 있으면 거기에 이어 붙인다."""
    # 같은 발주서로 동시에 만들지 않도록 발주서를 잠근다
    order = _ready_document(session, owner, order_id, DocumentType.PURCHASE_ORDER, lock=True)
    waiting = session.scalar(
        select(Reconciliation).where(
            Reconciliation.order_id == order.id, Reconciliation.statement_id.is_(None)
        )
    )
    if statement_id is None:
        if waiting:
            raise ConflictError(f"이미 거래명세서를 기다리고 있습니다 (대조 {waiting.id})")
        found = Reconciliation(order_id=order.id, status=ReconciliationStatus.WAITING)
    else:
        statement = _ready_document(session, owner, statement_id, DocumentType.DELIVERY_STATEMENT)
        same = session.scalar(
            select(Reconciliation).where(
                Reconciliation.order_id == order.id, Reconciliation.statement_id == statement.id
            )
        )
        if same:
            raise ConflictError(f"이미 대조한 서류입니다 (대조 {same.id})")
        found = waiting or Reconciliation(order_id=order.id)
        found.statement_id = statement.id
        found.status = ReconciliationStatus.PROCESSING
    session.add(found)
    session.flush()
    return found


def restart(session: Session, reconciliation_id: int) -> Reconciliation:
    """실패했거나 임베딩을 쓰지 못한 대조를 다시 비교한다."""
    found = _lock(session, reconciliation_id)
    if found.status is not ReconciliationStatus.FAILED and not (
        found.status in OPEN and found.embedding_error
    ):
        raise ConflictError("실패했거나 규칙으로만 연결한 대조만 다시 비교할 수 있습니다")
    found.status, found.error = ReconciliationStatus.PROCESSING, None
    return found


def complete(session: Session, reconciliation_id: int) -> Reconciliation:
    found = _lock_open(session, reconciliation_id)
    left = [line.id for line in _current(session, found) if needs_action(line)]
    if left:
        raise UnfinishedError(left)
    found.status, found.completed_at = ReconciliationStatus.COMPLETED, datetime.now(UTC)
    return found


def fail_interrupted(session: Session) -> int:
    """서버가 꺼져 처리 중에 남은 대조를 실패로 바꾼다. 서버를 켤 때 한 번 부른다."""
    changed = session.scalars(
        update(Reconciliation)
        .where(Reconciliation.status == ReconciliationStatus.PROCESSING)
        .values(status=ReconciliationStatus.FAILED, error=STOPPED)
        .returning(Reconciliation.id)
    )
    return len(changed.all())


def needs_action(line: ReconciliationLine) -> bool:
    """담당자가 아직 처리하지 않았는지. 후보는 연결하거나 다른 품목으로 정해야 없어진다."""
    if line.kind is LineKind.CANDIDATE:
        return True
    if line.codes == [ResultCode.MATCH]:
        return False
    return not any(review.action in HANDLED for review in line.reviews)


def _ready_document(
    session: Session, owner: str, document_id: int, doc_type: DocumentType, lock: bool = False
) -> Document:
    document = session.get(Document, document_id, with_for_update=lock)
    if document is None or document.owner != owner:
        raise NotFoundError(f"서류가 없습니다: {document_id}")
    if document.doc_type is not doc_type:
        raise ConflictError(f"서류의 종류가 맞지 않습니다: {document_id}")
    if document.status is not DocumentStatus.EXTRACTED:
        raise ConflictError(f"읽기를 마친 서류만 쓸 수 있습니다: {document_id}")
    return document


def _lock(session: Session, reconciliation_id: int) -> Reconciliation:
    found = session.get(
        Reconciliation, reconciliation_id, with_for_update=True, populate_existing=True
    )
    if found is None:
        raise NotFoundError("대조가 없습니다")
    return found


def _lock_open(session: Session, reconciliation_id: int) -> Reconciliation:
    found = _lock(session, reconciliation_id)
    if found.status not in OPEN:
        raise ConflictError(f"지금은 처리할 수 없는 대조입니다 ({found.status})")
    return found


def _current(session: Session, found: Reconciliation) -> list[ReconciliationLine]:
    lines = session.scalars(
        select(ReconciliationLine)
        .where(
            ReconciliationLine.reconciliation_id == found.id,
            ReconciliationLine.superseded_at.is_(None),
        )
        .order_by(ReconciliationLine.id)
    )
    return list(lines)


# 비교


def compare(
    session: Session,
    found: Reconciliation,
    meaning: Meaning,
    *,
    changed_lines: Collection[int] = (),
    changed_documents: Collection[int] = (),
) -> None:
    """비교해서 저장한다. 달라지지 않은 결과는 그대로 두어 담당자의 처리가 남게 한다."""
    order, statement = found.order, found.statement
    assert statement is not None
    order_values, statement_values = effective(order), effective(statement)
    decisions = _decisions(session, found, order, statement)
    fallback, embedding_error = meaning.prepare(order_values, statement_values, decisions)
    result = reconcile(order_values, statement_values, fallback, decisions)

    new = [
        *(
            _result_line(
                line,
                order,
                statement,
                decisions,
                result.order_validation,
                result.statement_validation,
            )
            for line in result.lines
        ),
        *(
            ReconciliationLine(
                kind=LineKind.CANDIDATE,
                order_line_id=order.lines[pair.order_line - 1].id,
                statement_line_id=statement.lines[pair.statement_line - 1].id,
                codes=[],
                unchecked=[],
                similarity=pair.similarity,
            )
            for pair in result.candidates
        ),
        *_document_lines(order, result.order_validation),
        *_document_lines(statement, result.statement_validation),
    ]
    # 값을 고친 행은 결과가 같아 보여도 전에 한 처리를 이어받지 않는다
    kept = {
        _content(line): line
        for line in _current(session, found)
        if line.order_line_id not in changed_lines
        and line.statement_line_id not in changed_lines
        and line.document_id not in changed_documents
    }
    now = datetime.now(UTC)
    keep_ids = {kept[_content(line)].id for line in new if _content(line) in kept}
    for line in _current(session, found):
        if line.id not in keep_ids:
            line.superseded_at = now
    for line in new:
        if _content(line) not in kept:
            line.reconciliation_id = found.id
            session.add(line)

    matched = all(line.codes == [ResultCode.MATCH] for line in new)
    found.status = ReconciliationStatus.MATCHED if matched else ReconciliationStatus.NEEDS_REVIEW
    found.error = None
    found.rules_version = RULES_VERSION
    found.embedding_error = embedding_error
    session.flush()


def effective(document: Document) -> ExtractedDocument:
    """담당자가 고친 값이 있으면 그 값을, 없으면 AI가 읽은 값을 쓴다."""

    def text(value: Decimal | None) -> str | None:
        return None if value is None else str(value)

    lines = []
    for line in document.lines:
        quantity = _pick(line.corrected_quantity, line.quantity)
        unit_price = _pick(line.corrected_unit_price, line.unit_price)
        amount = _pick(line.corrected_amount, line.amount)
        raw = RawLine(
            page=line.page,
            line_no=line.line_no,
            item_name=_pick(line.corrected_item_name, line.item_name),
            spec=_pick(line.corrected_spec, line.spec),
            quantity=text(quantity),
            unit=_pick(line.corrected_unit, line.unit),
            unit_price=text(unit_price),
            amount=text(amount),
        )
        lines.append(
            ExtractedLine(raw=raw, quantity=quantity, unit_price=unit_price, amount=amount)
        )
    supply = _pick(document.corrected_supply_amount, document.supply_amount)
    tax = _pick(document.corrected_tax_amount, document.tax_amount)
    total = _pick(document.corrected_total_amount, document.total_amount)
    return ExtractedDocument(
        raw=RawDocument(
            doc_type=document.doc_type,
            document_no=document.document_no,
            order_no=document.order_no,
            date=document.document_date,
            supplier=document.supplier,
            buyer=document.buyer,
            supply_amount=text(supply),
            tax_amount=text(tax),
            total_amount=text(total),
            lines=tuple(line.raw for line in lines),
        ),
        supply_amount=supply,
        tax_amount=tax,
        total_amount=total,
        lines=tuple(lines),
    )


def _pick[T](corrected: T | None, original: T | None) -> T | None:
    return original if corrected is None else corrected


def _decisions(
    session: Session, found: Reconciliation, order: Document, statement: Document
) -> Decisions:
    """처리 기록에서 쌍마다 마지막 결정을 찾는다."""
    order_positions = {line.id: line.position for line in order.lines}
    statement_positions = {line.id: line.position for line in statement.lines}
    last: dict[tuple[int, int], ReviewAction] = {}
    for review in session.scalars(
        select(Review)
        .join(Review.line)
        .where(
            ReconciliationLine.reconciliation_id == found.id,
            Review.action.in_((ReviewAction.LINK, ReviewAction.REJECT)),
        )
        .order_by(Review.id)
    ):
        pair = review.after or {}
        key = (
            order_positions[pair["order_line_id"]],
            statement_positions[pair["statement_line_id"]],
        )
        last[key] = review.action
    return Decisions(
        frozenset(pair for pair, action in last.items() if action is ReviewAction.LINK),
        frozenset(pair for pair, action in last.items() if action is ReviewAction.REJECT),
    )


def _result_line(
    line: LineResult,
    order: Document,
    statement: Document,
    decisions: Decisions,
    order_validation: Validation,
    statement_validation: Validation,
) -> ReconciliationLine:
    order_line = order.lines[line.order_line - 1] if line.order_line else None
    statement_line = statement.lines[line.statement_line - 1] if line.statement_line else None
    codes, unchecked = list(line.codes), list(line.unchecked)
    # 금액이 비어 계산을 확인하지 못한 행을 일치로 보여주지 않는다
    for item, validation in (
        (order_line, order_validation),
        (statement_line, statement_validation),
    ):
        if item and (Check.LINE_AMOUNT, item.position) in validation.skipped:
            values = {
                "quantity": _pick(item.corrected_quantity, item.quantity),
                "unit_price": _pick(item.corrected_unit_price, item.unit_price),
                "amount": _pick(item.corrected_amount, item.amount),
            }
            unchecked += [
                name for name, value in values.items() if value is None and name not in unchecked
            ]
    if unchecked and ResultCode.MATCH in codes:
        codes.remove(ResultCode.MATCH)

    linked_by = None
    if line.order_line and line.statement_line:
        manual = (line.order_line, line.statement_line) in decisions.linked
        linked_by = LinkedBy.MANUAL if manual else LinkedBy.AUTO
    return ReconciliationLine(
        kind=LineKind.RESULT,
        order_line_id=order_line.id if order_line else None,
        statement_line_id=statement_line.id if statement_line else None,
        codes=codes,
        unchecked=unchecked,
        similarity=line.similarity,
        linked_by=linked_by,
        quantity_diff=line.quantity_diff,
        unit_price_diff=line.unit_price_diff,
    )


def _document_lines(document: Document, validation: Validation) -> list[ReconciliationLine]:
    """문서 전체의 계산. 틀린 계산은 하나씩, 값이 없어 못 한 계산은 한 줄로 모은다."""
    lines = [
        ReconciliationLine(
            kind=LineKind.DOCUMENT,
            document_id=document.id,
            codes=[ResultCode.AMOUNT_ERROR],
            unchecked=[],
            amount_check=error.check,
            expected=error.expected,
            actual=error.actual,
        )
        for error in validation.errors
        if error.line is None
    ]
    skipped = [str(check) for check, line in validation.skipped if line is None]
    if skipped:
        lines.append(
            ReconciliationLine(
                kind=LineKind.DOCUMENT, document_id=document.id, codes=[], unchecked=skipped
            )
        )
    return lines


def _content(line: ReconciliationLine) -> tuple[Any, ...]:
    """두 결과가 같은지 견줄 값."""
    return (
        line.kind,
        line.order_line_id,
        line.statement_line_id,
        line.document_id,
        tuple(line.codes),
        tuple(line.unchecked),
        line.similarity,
        line.linked_by,
        line.quantity_diff,
        line.unit_price_diff,
        line.amount_check,
        line.expected,
        line.actual,
    )


# 담당자의 처리


def review_line(
    session: Session, line_id: int, action: ReviewAction, reason: str | None, meaning: Meaning
) -> Reconciliation:
    """승인, 문의, 후보 연결, 다른 품목 처리."""
    line = session.get(ReconciliationLine, line_id)
    if line is None:
        raise NotFoundError("대조 결과가 없습니다")
    found = _lock_open(session, line.reconciliation_id)
    session.refresh(line)
    if line.superseded_at is not None:
        raise ConflictError("다시 비교해 바뀐 결과입니다. 새 결과에서 처리해 주세요")

    pair = None
    if action in HANDLED:
        if line.kind is LineKind.CANDIDATE:
            raise ConflictError("후보는 연결하거나 다른 품목으로 정해 주세요")
    else:
        if action is ReviewAction.LINK and line.kind is not LineKind.CANDIDATE:
            raise ConflictError("후보만 연결할 수 있습니다")
        if line.order_line_id is None or line.statement_line_id is None:
            raise ConflictError("이어진 품목이 없습니다")
        pair = _pair(line.order_line_id, line.statement_line_id)
    session.add(Review(reconciliation_line_id=line.id, action=action, reason=reason, after=pair))
    session.flush()
    if pair:
        compare(session, found, meaning)
    return found


def link_lines(
    session: Session,
    reconciliation_id: int,
    order_line_id: int,
    statement_line_id: int,
    reason: str | None,
    meaning: Meaning,
) -> Reconciliation:
    """자동으로 잇지 못한 두 행을 담당자가 직접 연결한다."""
    found = _lock_open(session, reconciliation_id)
    order_line = session.get(DocumentLine, order_line_id)
    statement_line = session.get(DocumentLine, statement_line_id)
    if order_line is None or order_line.document_id != found.order_id:
        raise NotFoundError("이 대조의 발주서에 없는 품목입니다")
    if statement_line is None or statement_line.document_id != found.statement_id:
        raise NotFoundError("이 대조의 거래명세서에 없는 품목입니다")
    current = _current(session, found)
    for line in current:
        if line.linked_by and (
            line.order_line_id == order_line_id or line.statement_line_id == statement_line_id
        ):
            raise ConflictError("이미 연결된 품목입니다. 먼저 그 연결을 다른 품목으로 정해 주세요")
    target = next(line for line in current if line.order_line_id == order_line_id)
    session.add(
        Review(
            reconciliation_line_id=target.id,
            action=ReviewAction.LINK,
            reason=reason,
            after=_pair(order_line_id, statement_line_id),
        )
    )
    session.flush()
    compare(session, found, meaning)
    return found


def _pair(order_line_id: int, statement_line_id: int) -> dict[str, Any]:
    return {"order_line_id": order_line_id, "statement_line_id": statement_line_id}


# 값 수정


def correct_line(
    session: Session,
    line_id: int,
    values: Mapping[str, str | Decimal | None],
    reason: str | None,
    meaning: Meaning,
) -> Document:
    """품목 행의 값을 고치고, 이 서류를 쓰는 대조를 다시 비교한다."""
    line = session.get(DocumentLine, line_id)
    if line is None:
        raise NotFoundError("품목이 없습니다")
    document, open_ones = _editable(session, line.document_id)
    session.refresh(line)
    before, after = _apply(line, values)
    target = {"document_line_id": line.id}
    for found in open_ones:
        for result in _current(session, found):
            if line.id in (result.order_line_id, result.statement_line_id):
                session.add(_correction(result, target, before, after, reason))
        session.flush()
        compare(session, found, meaning, changed_lines=(line.id,))
    return document


def correct_document(
    session: Session,
    document_id: int,
    values: Mapping[str, Decimal | None],
    reason: str | None,
    meaning: Meaning,
) -> Document:
    """공급가액, 세액, 합계를 고치고, 이 서류를 쓰는 대조를 다시 비교한다."""
    document, open_ones = _editable(session, document_id)
    before, after = _apply(document, values)
    target = {"document_id": document.id}
    for found in open_ones:
        for result in _current(session, found):
            if result.document_id == document.id:
                session.add(_correction(result, target, before, after, reason))
        session.flush()
        compare(session, found, meaning, changed_documents=(document.id,))
    return document


def _editable(session: Session, document_id: int) -> tuple[Document, list[Reconciliation]]:
    """서류와 다시 비교할 대조를 잠근다. 완료한 대조에 쓴 서류는 고치지 않는다."""
    document = session.get(Document, document_id, with_for_update=True, populate_existing=True)
    if document is None:
        raise NotFoundError("서류가 없습니다")
    if document.status is not DocumentStatus.EXTRACTED:
        raise ConflictError("읽기를 마친 서류만 고칠 수 있습니다")
    related = session.scalars(
        select(Reconciliation)
        .where(
            or_(Reconciliation.order_id == document_id, Reconciliation.statement_id == document_id)
        )
        .order_by(Reconciliation.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()
    for found in related:
        if found.status is ReconciliationStatus.COMPLETED:
            raise ConflictError(f"완료한 대조에 쓴 서류는 고칠 수 없습니다 (대조 {found.id})")
        if found.status is ReconciliationStatus.PROCESSING:
            raise ConflictError(f"비교가 끝난 뒤에 고쳐 주세요 (대조 {found.id})")
    return document, [found for found in related if found.status in OPEN]


def _apply(
    target: Document | DocumentLine, values: Mapping[str, str | Decimal | None]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """고친 값을 따로 저장하고 앞뒤의 값을 돌려준다. None이면 고친 값을 지운다."""
    before: dict[str, Any] = {}
    after: dict[str, Any] = {}
    for name, value in values.items():
        column, original = f"corrected_{name}", getattr(target, name)
        before[name] = _json(_pick(getattr(target, column), original))
        setattr(target, column, value)
        after[name] = _json(_pick(value, original))
    return before, after


def _json(value: str | Decimal | None) -> str | None:
    return None if value is None else str(value)


def _correction(
    line: ReconciliationLine,
    target: dict[str, Any],
    before: dict[str, Any],
    after: dict[str, Any],
    reason: str | None,
) -> Review:
    return Review(
        reconciliation_line_id=line.id,
        action=ReviewAction.CORRECT,
        reason=reason,
        before=target | before,
        after=target | after,
    )
