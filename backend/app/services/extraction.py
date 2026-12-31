"""서류 읽기의 흐름. 시작, 결과 저장, 실패 기록, 다시 시도."""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import update
from sqlalchemy.orm import Session, sessionmaker

from app.core.schema import DocumentType, ExtractedDocument
from app.db.models import Document, DocumentLine, DocumentStatus, ExtractionRun
from app.llm.base import Attempt, ExtractionError, LlmClient, extract
from app.llm.prompts import PROMPT_VERSION

logger = logging.getLogger(__name__)

STOPPED = "읽는 중에 서버가 꺼졌습니다. 다시 시도해 주세요"
UNEXPECTED = "서류를 처리하지 못했습니다. 다시 시도해 주세요"
TYPE_NAMES = {
    DocumentType.PURCHASE_ORDER: "발주서",
    DocumentType.DELIVERY_STATEMENT: "거래명세서",
}


@dataclass(frozen=True)
class Extractor:
    """백그라운드에서 서류 한 장을 읽는다. 요청과 다른 DB 세션을 쓴다."""

    sessions: sessionmaker[Session]
    client: LlmClient
    upload_dir: Path

    def run(self, document_id: int) -> None:
        try:
            self._run(document_id)
        except Exception:
            # 어떤 오류든 PROCESSING에 남기지 않는다. 자세한 내용은 서버 기록에만 남긴다
            logger.exception("서류 %s 처리 실패", document_id)
            with self.sessions.begin() as session:
                _fail(session.get_one(Document, document_id), UNEXPECTED)

    def _run(self, document_id: int) -> None:
        with self.sessions() as session:
            document = session.get_one(Document, document_id)
            path, media_type = self.upload_dir / document.stored_name, document.content_type
        # AI를 기다리는 동안 DB 연결을 잡고 있지 않는다
        extracted: ExtractedDocument | None = None
        error = ""
        try:
            result = extract(self.client, path.read_bytes(), media_type)
        except ExtractionError as failure:
            attempts, error = failure.attempts, str(failure)
        else:
            attempts, extracted = result.attempts, result.document
        # 결과를 저장하다 실패해도 호출 기록은 남도록 먼저 저장한다
        with self.sessions.begin() as session:
            session.add_all(_runs(document_id, self.client.model, attempts))
        with self.sessions.begin() as session:
            document = session.get_one(Document, document_id)
            if extracted is not None:
                error = _problem(document.doc_type, extracted)
            if extracted is None or error:
                _fail(document, error)
            else:
                _store(document, extracted)


def _problem(expected: DocumentType, extracted: ExtractedDocument) -> str:
    actual = extracted.raw.doc_type
    if actual != expected:
        return (
            f"{TYPE_NAMES[expected]}로 올렸지만 {TYPE_NAMES[actual]}로 보입니다."
            " 종류를 확인해 다시 올려 주세요"
        )
    return "" if extracted.lines else "품목을 찾지 못했습니다"


def _fail(document: Document, error: str) -> None:
    document.status, document.error = DocumentStatus.FAILED, error


def _runs(document_id: int, model: str, attempts: Sequence[Attempt]) -> list[ExtractionRun]:
    return [
        ExtractionRun(
            document_id=document_id,
            model=model,
            prompt_version=PROMPT_VERSION,
            response=attempt.response.raw if attempt.response else None,
            input_tokens=attempt.response.usage.input_tokens if attempt.response else None,
            output_tokens=attempt.response.usage.output_tokens if attempt.response else None,
            seconds=attempt.seconds,
            error=attempt.error,
        )
        for attempt in attempts
    ]


def _store(document: Document, extracted: ExtractedDocument) -> None:
    raw = extracted.raw
    document.status = DocumentStatus.EXTRACTED
    document.error = None
    document.document_no = raw.document_no
    document.order_no = raw.order_no
    document.document_date = raw.date
    document.supplier = raw.supplier
    document.buyer = raw.buyer
    document.supply_amount = extracted.supply_amount
    document.tax_amount = extracted.tax_amount
    document.total_amount = extracted.total_amount
    document.lines = [
        DocumentLine(
            position=position,
            page=line.raw.page,
            line_no=line.raw.line_no,
            item_name=line.raw.item_name,
            spec=line.raw.spec,
            quantity=line.quantity,
            unit=line.raw.unit,
            unit_price=line.unit_price,
            amount=line.amount,
        )
        for position, line in enumerate(extracted.lines, start=1)
    ]


def restart(session: Session, document_id: int) -> bool:
    """실패한 서류를 다시 처리 중으로 바꾼다. 동시에 눌러도 한 번만 True가 된다."""
    changed = session.scalar(
        update(Document)
        .where(Document.id == document_id, Document.status == DocumentStatus.FAILED)
        .values(status=DocumentStatus.PROCESSING, error=None)
        .returning(Document.id)
    )
    return changed is not None


def fail_interrupted(session: Session) -> int:
    """서버가 꺼져 처리 중에 남은 서류를 실패로 바꾼다. 서버를 켤 때 한 번 부른다."""
    changed = session.scalars(
        update(Document)
        .where(Document.status == DocumentStatus.PROCESSING)
        .values(status=DocumentStatus.FAILED, error=STOPPED)
        .returning(Document.id)
    )
    return len(changed.all())
