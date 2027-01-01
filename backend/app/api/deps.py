"""라우터가 함께 쓰는 것."""

from collections.abc import Callable, Iterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.services.extraction import Extractor
from app.services.reconciliation import Reconciler
from app.services.usage import UsageLimiter


def get_extractor(request: Request) -> Extractor:
    extractor: Extractor = request.app.state.extractor
    return extractor


def get_reconciler(request: Request) -> Reconciler:
    reconciler: Reconciler = request.app.state.reconciler
    return reconciler


def get_read_guard(request: Request) -> Callable[[Session], None]:
    """서류를 읽기 전에 부르는 함수. 한도를 넘었으면 LimitError를 낸다."""
    limiter: UsageLimiter | None = request.app.state.limiter
    header: str | None = request.app.state.visitor_header
    connected = request.client.host if request.client else ""
    address = request.headers.get(header, "") if header else connected

    def guard(session: Session) -> None:
        if limiter is not None:
            limiter.start_read(session, address)

    return guard


ReadGuardDep = Annotated[Callable[[Session], None], Depends(get_read_guard)]
ExtractorDep = Annotated[Extractor, Depends(get_extractor)]
ReconcilerDep = Annotated[Reconciler, Depends(get_reconciler)]


def get_session(extractor: ExtractorDep) -> Iterator[Session]:
    with extractor.sessions() as session:
        yield session


# 백그라운드 작업이 끝날 때까지 연결을 잡고 있지 않도록 응답을 보내기 전에 닫는다
SessionDep = Annotated[Session, Depends(get_session, scope="function")]
