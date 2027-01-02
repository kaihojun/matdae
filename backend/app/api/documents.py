"""서류 업로드, 조회, 다시 읽기, 값 수정."""

import unicodedata
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import or_, select

from app.api.deps import ExtractorDep, ReadGuardDep, ReconcilerDep, SessionDep
from app.api.schemas import DocumentCorrection, DocumentOut, DocumentSummary, LineCorrection
from app.api.visitors import (
    OwnerDep,
    UploaderDep,
    check_document,
    check_document_line,
)
from app.core.schema import DocumentType
from app.db.models import Document, DocumentStatus, Reconciliation
from app.services.deletion import delete_document
from app.services.extraction import restart
from app.services.files import (
    MAX_FILE_BYTES,
    STORED_EXTENSIONS,
    FileError,
    FileTooLarge,
    FileTypeError,
    check_file,
    save_file,
)
from app.services.photos import remove_metadata
from app.services.reconciliation import correct_document, correct_line

router = APIRouter(prefix="/api/documents", tags=["서류"])
lines = APIRouter(prefix="/api/document-lines", tags=["서류"])
MAX_NAME = 200
MINE = [Depends(check_document)]


def _clean_name(name: str) -> str:
    """보여주기만 할 이름. 경로와 제어 문자를 뺀다."""
    last = unicodedata.normalize("NFC", name).replace("\\", "/").rsplit("/", 1)[-1]
    return "".join(letter for letter in last if letter.isprintable())[-MAX_NAME:]


@router.post("", status_code=202, summary="서류 올리기")
def upload(
    doc_type: Annotated[DocumentType, Form()],
    file: UploadFile,
    tasks: BackgroundTasks,
    extractor: ExtractorDep,
    guard: ReadGuardDep,
    owner: UploaderDep,
    session: SessionDep,
) -> DocumentOut:
    """파일을 검사해 저장하고 읽기를 시작한다. 결과는 조회로 확인한다.

    사진은 찍은 위치 같은 부가 정보를 지우고 저장한다.
    """
    name = _clean_name(file.filename or "")
    data = file.file.read(MAX_FILE_BYTES + 1)
    try:
        media_type = check_file(name, data)
        data = remove_metadata(data, media_type)
    except FileTooLarge as error:
        raise HTTPException(413, str(error)) from error
    except FileTypeError as error:
        raise HTTPException(415, str(error)) from error
    except FileError as error:
        raise HTTPException(422, str(error)) from error

    guard(session)
    stored = save_file(extractor.upload_dir, data, media_type)
    try:
        document = Document(
            owner=owner,
            doc_type=doc_type,
            status=DocumentStatus.PROCESSING,
            original_name=name,
            stored_name=stored,
            content_type=media_type,
        )
        session.add(document)
        session.commit()
    except Exception:
        (extractor.upload_dir / stored).unlink(missing_ok=True)
        raise
    tasks.add_task(extractor.run, document.id)
    return DocumentOut.model_validate(document)


@router.get("", summary="서류 목록")
def read_all(
    owner: OwnerDep,
    session: SessionDep,
    unused: Annotated[bool, Query(description="아직 대조에 쓰지 않은 서류만")] = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[DocumentSummary]:
    """내가 올린 서류를 새로 올린 것부터 보여준다. 읽기에 실패한 서류도 나온다."""
    query = (
        select(Document)
        .where(Document.owner == owner)
        .order_by(Document.id.desc())
        .limit(limit)
        .offset(offset)
    )
    if unused:
        used = select(Reconciliation.id).where(
            or_(Reconciliation.order_id == Document.id, Reconciliation.statement_id == Document.id)
        )
        query = query.where(~used.exists())
    return [DocumentSummary.model_validate(document) for document in session.scalars(query)]


@router.get("/{document_id}", dependencies=MINE, summary="서류 보기")
def read(document_id: int, session: SessionDep) -> DocumentOut:
    document = session.get(Document, document_id)
    if document is None:
        raise HTTPException(404, "서류가 없습니다")
    return DocumentOut.model_validate(document)


@router.get(
    "/{document_id}/file",
    dependencies=MINE,
    summary="원본 파일 보기",
    response_class=FileResponse,
    responses={200: {"content": {kind: {} for kind in STORED_EXTENSIONS}}},
)
def read_file(document_id: int, extractor: ExtractorDep, session: SessionDep) -> FileResponse:
    document = session.get(Document, document_id)
    if document is None:
        raise HTTPException(404, "서류가 없습니다")
    path = extractor.upload_dir / document.stored_name
    if not path.is_file():
        raise HTTPException(404, "원본 파일이 없습니다")
    return FileResponse(
        path,
        media_type=document.content_type,
        filename=document.original_name,
        content_disposition_type="inline",
        # 브라우저가 내용을 보고 다른 형식으로 바꿔 열지 않게 한다
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-cache"},
    )


@router.post(
    "/{document_id}/retry", dependencies=MINE, status_code=202, summary="실패한 서류 다시 읽기"
)
def retry(
    document_id: int,
    tasks: BackgroundTasks,
    extractor: ExtractorDep,
    guard: ReadGuardDep,
    session: SessionDep,
) -> DocumentOut:
    document = session.get(Document, document_id)
    if document is None:
        raise HTTPException(404, "서류가 없습니다")
    if document.status == DocumentStatus.FAILED:
        guard(session)
    if not restart(session, document_id):
        raise HTTPException(409, "실패한 서류만 다시 읽을 수 있습니다")
    session.commit()
    tasks.add_task(extractor.run, document_id)
    return read(document_id, session)


@router.delete("/{document_id}", dependencies=MINE, status_code=204, summary="서류 삭제하기")
def remove(document_id: int, extractor: ExtractorDep, session: SessionDep) -> None:
    """원본 파일과 읽은 값을 지운다. 대조에 쓴 서류는 대조를 먼저 지워야 한다."""
    stored = delete_document(session, document_id)
    session.commit()
    (extractor.upload_dir / stored).unlink(missing_ok=True)


@router.patch("/{document_id}", dependencies=MINE, summary="공급가액, 세액, 합계 고치기")
def correct(
    document_id: int, body: DocumentCorrection, reconciler: ReconcilerDep, session: SessionDep
) -> DocumentOut:
    """AI가 읽은 값은 그대로 두고 고친 값을 따로 저장한다. 이 서류를 쓴 대조는 다시 비교한다."""
    correct_document(session, document_id, body.values(), body.reason, reconciler.meaning)
    session.commit()
    return read(document_id, session)


@lines.patch("/{line_id}", dependencies=[Depends(check_document_line)], summary="품목의 값 고치기")
def correct_item(
    line_id: int, body: LineCorrection, reconciler: ReconcilerDep, session: SessionDep
) -> DocumentOut:
    """AI가 읽은 값은 그대로 두고 고친 값을 따로 저장한다. 이 서류를 쓴 대조는 다시 비교한다."""
    document = correct_line(session, line_id, body.values(), body.reason, reconciler.meaning)
    session.commit()
    return read(document.id, session)
