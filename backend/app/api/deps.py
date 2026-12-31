"""라우터가 함께 쓰는 것."""

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.services.extraction import Extractor
from app.services.reconciliation import Reconciler


def get_extractor(request: Request) -> Extractor:
    extractor: Extractor = request.app.state.extractor
    return extractor


def get_reconciler(request: Request) -> Reconciler:
    reconciler: Reconciler = request.app.state.reconciler
    return reconciler


ExtractorDep = Annotated[Extractor, Depends(get_extractor)]
ReconcilerDep = Annotated[Reconciler, Depends(get_reconciler)]


def get_session(extractor: ExtractorDep) -> Iterator[Session]:
    with extractor.sessions() as session:
        yield session


# 백그라운드 작업이 끝날 때까지 연결을 잡고 있지 않도록 응답을 보내기 전에 닫는다
SessionDep = Annotated[Session, Depends(get_session, scope="function")]
