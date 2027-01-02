"""대조 만들기, 결과 보기, 담당자의 처리, 완료, 기록과 내보내기."""

from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.api.deps import ReconcilerDep, SessionDep
from app.api.schemas import (
    ChangeOut,
    DocumentSummary,
    HistoryOut,
    LineOut,
    LinkIn,
    ReconciliationIn,
    ReconciliationOut,
    ReconciliationSummary,
    ResultOut,
    ReviewIn,
    ReviewOut,
)
from app.api.visitors import OwnerDep, check_reconciliation, check_result_line
from app.db.models import Document, LineKind, Reconciliation, ReconciliationLine
from app.services import reconciliation as service
from app.services.deletion import delete_reconciliation
from app.services.errors import ConflictError
from app.services.export import STATUS_NAMES, export, file_name
from app.services.history import read_history

router = APIRouter(prefix="/api/reconciliations", tags=["대조"])
lines = APIRouter(prefix="/api/reconciliation-lines", tags=["대조"])

LOAD = (
    selectinload(Reconciliation.order),
    selectinload(Reconciliation.statement),
    selectinload(Reconciliation.lines.and_(ReconciliationLine.superseded_at.is_(None))).options(
        selectinload(ReconciliationLine.order_line),
        selectinload(ReconciliationLine.statement_line),
        selectinload(ReconciliationLine.reviews),
    ),
)
KINDS = list(LineKind)
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MINE = [Depends(check_reconciliation)]


def _summary(found: Reconciliation) -> ReconciliationSummary:
    return ReconciliationSummary(
        id=found.id,
        status=found.status,
        remaining=sum(service.needs_action(line) for line in found.lines),
        error=found.error,
        embedding_error=found.embedding_error,
        order=DocumentSummary.model_validate(found.order),
        statement=DocumentSummary.model_validate(found.statement) if found.statement else None,
        created_at=found.created_at,
        completed_at=found.completed_at,
    )


def _result(line: ReconciliationLine) -> ResultOut:
    return ResultOut(
        id=line.id,
        kind=line.kind,
        needs_action=service.needs_action(line),
        codes=line.codes,
        unchecked=line.unchecked,
        order_line=LineOut.model_validate(line.order_line) if line.order_line else None,
        statement_line=LineOut.model_validate(line.statement_line) if line.statement_line else None,
        quantity_diff=line.quantity_diff,
        unit_price_diff=line.unit_price_diff,
        similarity=line.similarity,
        linked_by=line.linked_by,
        document_id=line.document_id,
        amount_check=line.amount_check,
        expected=line.expected,
        actual=line.actual,
        reviews=[ReviewOut.model_validate(review) for review in line.reviews],
    )


def _place(line: ReconciliationLine) -> tuple[int, bool, int, int]:
    """품목, 후보, 문서 순서. 품목은 발주서의 순서를 따르고 명세서에만 있는 행은 뒤에 둔다."""
    order, statement = line.order_line, line.statement_line
    return (
        KINDS.index(line.kind),
        order is None,
        order.position if order else statement.position if statement else 0,
        line.id,
    )


def _load(session: Session, reconciliation_id: int) -> Reconciliation:
    session.expire_all()
    found = session.scalar(
        select(Reconciliation).where(Reconciliation.id == reconciliation_id).options(*LOAD)
    )
    if found is None:
        raise HTTPException(404, "대조가 없습니다")
    return found


def _view(session: Session, reconciliation_id: int) -> ReconciliationOut:
    found = _load(session, reconciliation_id)
    return ReconciliationOut(
        **dict(_summary(found)),
        rules_version=found.rules_version,
        lines=[_result(line) for line in sorted(found.lines, key=_place)],
    )


@router.post("", status_code=202, summary="두 서류 대조하기")
def create(
    body: ReconciliationIn,
    tasks: BackgroundTasks,
    reconciler: ReconcilerDep,
    owner: OwnerDep,
    session: SessionDep,
) -> ReconciliationOut:
    """statement_id를 빼면 거래명세서를 기다린다. 나중에 같은 발주서로 다시 보내면 이어진다."""
    found = service.create(session, owner, body.order_id, body.statement_id)
    session.commit()
    if found.statement_id is not None:
        tasks.add_task(reconciler.run, found.id)
    return _view(session, found.id)


@router.get("", summary="대조 목록")
def read_all(
    owner: OwnerDep,
    session: SessionDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[ReconciliationSummary]:
    """내 대조를 새로 만든 것부터 보여준다."""
    found = session.scalars(
        select(Reconciliation)
        .join(Reconciliation.order)
        .where(Document.owner == owner)
        .options(*LOAD)
        .order_by(Reconciliation.id.desc())
        .limit(limit)
        .offset(offset)
    )
    return [_summary(item) for item in found]


@router.get("/{reconciliation_id}", dependencies=MINE, summary="대조 결과")
def read(reconciliation_id: int, session: SessionDep) -> ReconciliationOut:
    return _view(session, reconciliation_id)


@router.delete("/{reconciliation_id}", dependencies=MINE, status_code=204, summary="대조 삭제하기")
def remove(reconciliation_id: int, session: SessionDep) -> None:
    """대조 결과와 처리 기록을 지운다. 서류는 남아 다시 대조할 수 있다."""
    delete_reconciliation(session, reconciliation_id)
    session.commit()


@router.get("/{reconciliation_id}/history", dependencies=MINE, summary="처리 기록")
def history(reconciliation_id: int, session: SessionDep) -> list[HistoryOut]:
    """담당자가 무엇을 어떻게 처리했는지 시간순으로 보여준다."""
    return [
        HistoryOut(
            created_at=entry.created_at,
            action=entry.action,
            reason=entry.reason,
            order_line=LineOut.model_validate(entry.order_line) if entry.order_line else None,
            statement_line=(
                LineOut.model_validate(entry.statement_line) if entry.statement_line else None
            ),
            document_id=entry.document.id if entry.document else None,
            changes=[ChangeOut.model_validate(change) for change in entry.changes],
        )
        for entry in read_history(session, _load(session, reconciliation_id))
    ]


@router.get(
    "/{reconciliation_id}/export",
    dependencies=MINE,
    summary="Excel 내려받기",
    response_class=Response,
    responses={200: {"content": {XLSX: {"schema": {"type": "string", "format": "binary"}}}}},
)
def download(reconciliation_id: int, session: SessionDep) -> Response:
    """대조 결과, 읽은 값과 고친 값, 처리 기록을 시트로 나눠 담는다. 완료 전에도 받을 수 있다."""
    found = _load(session, reconciliation_id)
    if found.status not in STATUS_NAMES:
        raise ConflictError(f"비교를 마친 대조만 내려받을 수 있습니다 ({found.status})")
    content = export(found, sorted(found.lines, key=_place), read_history(session, found))
    name = quote(file_name(found))
    disposition = f"attachment; filename=\"matdae_{found.id}.xlsx\"; filename*=UTF-8''{name}"
    return Response(content, media_type=XLSX, headers={"Content-Disposition": disposition})


@router.post(
    "/{reconciliation_id}/retry", dependencies=MINE, status_code=202, summary="다시 비교하기"
)
def retry(
    reconciliation_id: int, tasks: BackgroundTasks, reconciler: ReconcilerDep, session: SessionDep
) -> ReconciliationOut:
    """실패했거나 임베딩을 쓰지 못한 대조를 다시 비교한다. 담당자의 처리는 남는다."""
    service.restart(session, reconciliation_id)
    session.commit()
    tasks.add_task(reconciler.run, reconciliation_id)
    return _view(session, reconciliation_id)


@router.post("/{reconciliation_id}/links", dependencies=MINE, summary="두 품목 직접 연결하기")
def link(
    reconciliation_id: int, body: LinkIn, reconciler: ReconcilerDep, session: SessionDep
) -> ReconciliationOut:
    """자동으로 잇지 못한 발주 품목과 명세 품목을 잇고 다시 비교한다."""
    service.link_lines(
        session,
        reconciliation_id,
        body.order_line_id,
        body.statement_line_id,
        body.reason,
        reconciler.meaning,
    )
    session.commit()
    return _view(session, reconciliation_id)


@router.post("/{reconciliation_id}/complete", dependencies=MINE, summary="확인 완료")
def complete(reconciliation_id: int, session: SessionDep) -> ReconciliationOut:
    """처리하지 않은 항목이 있으면 거절하고 그 항목을 알려준다."""
    service.complete(session, reconciliation_id)
    session.commit()
    return _view(session, reconciliation_id)


@lines.post(
    "/{line_id}/reviews", dependencies=[Depends(check_result_line)], summary="항목 처리하기"
)
def review(
    line_id: int, body: ReviewIn, reconciler: ReconcilerDep, session: SessionDep
) -> ReconciliationOut:
    """승인(APPROVE), 문의(INQUIRE), 후보 연결(LINK), 다른 품목(REJECT)."""
    found = service.review_line(session, line_id, body.action, body.reason, reconciler.meaning)
    session.commit()
    return _view(session, found.id)
