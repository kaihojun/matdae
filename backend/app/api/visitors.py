"""로그인 없이 브라우저마다 자기 서류만 보게 한다.

브라우저에는 추측할 수 없는 값을 쿠키로 주고, DB에는 그 값을 되돌릴 수 없게 바꾼 주인 표시만 둔다.
"""

import hashlib
import re
import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select

from app.api.deps import SessionDep
from app.db.models import Document, DocumentLine, Reconciliation, ReconciliationLine

router = APIRouter(prefix="/api/visitor", tags=["방문자"])
DAYS = 30
NOBODY = ""
"""쿠키가 없는 사람. 주인이 없는 옛 서류(NULL)와도 같지 않아 아무것도 보지 못한다."""
_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")


def cookie_name(secure: bool) -> str:
    # __Host-가 붙으면 브라우저가 HTTPS와 이 주소에서만 받는다
    return "__Host-matdae_visitor" if secure else "matdae_visitor"


def _token(request: Request) -> str | None:
    value = request.cookies.get(cookie_name(request.app.state.cookie_secure), "")
    return value if _TOKEN.fullmatch(value) else None


def owner_of(token: str) -> str:
    # 값이 256비트 난수라 그대로 해시해도 되찾을 수 없다
    return hashlib.sha256(token.encode()).hexdigest()


def get_owner(request: Request) -> str:
    token = _token(request)
    return owner_of(token) if token else NOBODY


OwnerDep = Annotated[str, Depends(get_owner)]


def get_uploader(owner: OwnerDep) -> str:
    if owner == NOBODY:
        raise HTTPException(401, "쿠키를 허용한 뒤 화면을 새로 고쳐 다시 시도해 주세요")
    return owner


UploaderDep = Annotated[str, Depends(get_uploader)]


@router.post("", status_code=204, summary="이 브라우저를 구분할 쿠키 받기")
def enter(request: Request, response: Response) -> None:
    """이미 있으면 같은 값으로 기간만 늘린다. 서류를 올리기 전에 부른다."""
    # 다른 사이트가 부르면 쿠키가 오지 않아 새 값으로 바뀌고, 쓰던 서류를 잃게 된다
    if request.headers.get("sec-fetch-site", "same-origin") not in ("same-origin", "none"):
        raise HTTPException(403, "다른 사이트에서는 쓸 수 없습니다")
    secure: bool = request.app.state.cookie_secure
    response.set_cookie(
        cookie_name(secure),
        _token(request) or secrets.token_urlsafe(32),
        max_age=DAYS * 24 * 60 * 60,
        path="/",
        secure=secure,
        httponly=True,
        samesite="lax",
    )


# 아래는 주소에 번호가 있는 기능마다 붙인다. 남의 것이면 없는 것과 똑같이 답한다


def _require(found: int | None, message: str) -> None:
    if found is None:
        raise HTTPException(404, message)


def check_document(document_id: int, owner: OwnerDep, session: SessionDep) -> None:
    query = select(Document.id).where(Document.id == document_id, Document.owner == owner)
    _require(session.scalar(query), "서류가 없습니다")


def check_document_line(line_id: int, owner: OwnerDep, session: SessionDep) -> None:
    query = (
        select(DocumentLine.id)
        .join(DocumentLine.document)
        .where(DocumentLine.id == line_id, Document.owner == owner)
    )
    _require(session.scalar(query), "품목이 없습니다")


def check_reconciliation(reconciliation_id: int, owner: OwnerDep, session: SessionDep) -> None:
    query = (
        select(Reconciliation.id)
        .join(Reconciliation.order)
        .where(Reconciliation.id == reconciliation_id, Document.owner == owner)
    )
    _require(session.scalar(query), "대조가 없습니다")


def check_result_line(line_id: int, owner: OwnerDep, session: SessionDep) -> None:
    query = (
        select(ReconciliationLine.id)
        .join(ReconciliationLine.reconciliation)
        .join(Reconciliation.order)
        .where(ReconciliationLine.id == line_id, Document.owner == owner)
    )
    _require(session.scalar(query), "대조 결과가 없습니다")
