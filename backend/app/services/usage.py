"""실제 AI를 부르기 전에 하루 사용량을 확인하고 기록한다.

읽기 전에 먼저 기록하므로 동시에 눌러도 한도를 넘지 않고, 서버를 다시 켜도 이어서 센다.
"""

import hashlib
import hmac
import ipaddress
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session, sessionmaker

from app.config import Limits
from app.db.models import Document, DocumentStatus, ExtractionRun, UsageEvent, UsageKind
from app.llm.base import MAX_ATTEMPTS, MAX_OUTPUT_TOKENS, FatalLlmError, Price
from app.services.errors import LimitError

KOREA = timezone(timedelta(hours=9))
MAX_INPUT_TOKENS = 40_000
"""서류 한 장의 입력 상한. 글자를 가득 채운 PDF 한 장이 하루 요금을 다 쓰지 못하게 한다."""
SECRET_FILE = ".visitor-secret"
_LOCK = 7_310_001
"""한도를 확인하고 기록하는 동안 다른 요청을 기다리게 하는 잠금 번호."""
TOMORROW = "한국 시각 자정이 지나면 다시 쓸 수 있습니다"


def today() -> datetime:
    """한국 시각으로 오늘이 시작된 때."""
    return datetime.now(KOREA).replace(hour=0, minute=0, second=0, microsecond=0)


def worst_cost(price: Price) -> Decimal:
    """서류 한 장을 읽는 데 들 수 있는 가장 큰 금액. 재시도를 모두 쓴 경우다."""
    return price.cost(MAX_INPUT_TOKENS, MAX_OUTPUT_TOKENS) * MAX_ATTEMPTS


def load_secret(folder: Path) -> bytes:
    """방문자 표시를 만들 때 섞는 값. DB만 봐서는 주소를 알아낼 수 없도록 파일에 따로 둔다."""
    path = folder / SECRET_FILE
    if not path.exists():
        folder.mkdir(parents=True, exist_ok=True)
        path.write_bytes(secrets.token_bytes(32))
        path.chmod(0o600)
    return path.read_bytes()


def visitor_key(secret: bytes, address: str) -> str:
    """주소를 그대로 저장하지 않기 위한 표시."""
    try:
        ip = ipaddress.ip_address(address.strip())
    except ValueError:
        name = "unknown"  # 주소를 알 수 없으면 모두 한 사람으로 센다
    else:
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        # IPv6는 한 사람이 뒷자리를 마음대로 바꿀 수 있어 앞부분만 본다
        name = str(ip) if ip.version == 4 else str(ipaddress.ip_network((ip, 64), strict=False))
    return hmac.new(secret, name.encode(), hashlib.sha256).hexdigest()


@dataclass(frozen=True)
class UsageLimiter:
    sessions: sessionmaker[Session]
    limits: Limits
    model: str
    price: Price
    secret: bytes

    def start_read(self, session: Session, address: str) -> None:
        """서류 한 장을 읽어도 되는지 확인하고 기록한다. 안 되면 LimitError를 낸다.

        부른 쪽이 커밋해야 기록이 남고 잠금이 풀린다. 이번 서류를 처리 중으로 저장하기 전에 부른다.
        """
        self._lock(session)
        since, visitor = today(), visitor_key(self.secret, address)
        # 지난 날의 방문자 표시는 쓸 일이 없으므로 지운다
        session.execute(
            update(UsageEvent)
            .where(UsageEvent.created_at < since, UsageEvent.visitor.is_not(None))
            .values(visitor=None)
        )
        if self._count(session, UsageKind.READ, since) >= self.limits.reads:
            raise LimitError(f"오늘 읽을 수 있는 서류를 모두 읽었습니다. {TOMORROW}")
        if self._count(session, UsageKind.READ, since, visitor) >= self.limits.visitor_reads:
            raise LimitError(
                f"한 사람이 하루에 읽을 수 있는 {self.limits.visitor_reads}장을 모두 썼습니다."
                f" {TOMORROW}"
            )
        worst = worst_cost(self.price)
        left = self.limits.cost - self._spent(session, since)
        if left < worst:
            raise LimitError(f"오늘 쓸 수 있는 AI 요금을 모두 썼습니다. {TOMORROW}")
        reading = session.scalar(
            select(func.count())
            .select_from(Document)
            .where(Document.status == DocumentStatus.PROCESSING)
        )
        if left < worst * ((reading or 0) + 1):
            raise LimitError("지금 읽는 서류가 많습니다. 잠시 뒤 다시 시도해 주세요")
        session.add(UsageEvent(kind=UsageKind.READ, visitor=visitor))

    def start_meaning(self) -> None:
        """품목명을 임베딩으로 견줘도 되는지 확인하고 기록한다. 안 되면 규칙만 쓰게 한다."""
        with self.sessions.begin() as session:
            self._lock(session)
            if self._count(session, UsageKind.MEANING, today()) >= self.limits.meanings:
                raise FatalLlmError("오늘 품목명의 뜻을 비교할 수 있는 횟수를 모두 썼습니다")
            session.add(UsageEvent(kind=UsageKind.MEANING))

    @staticmethod
    def _lock(session: Session) -> None:
        session.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _LOCK})

    @staticmethod
    def _count(
        session: Session, kind: UsageKind, since: datetime, visitor: str | None = None
    ) -> int:
        query = (
            select(func.count())
            .select_from(UsageEvent)
            .where(UsageEvent.kind == kind, UsageEvent.created_at >= since)
        )
        if visitor is not None:
            query = query.where(UsageEvent.visitor == visitor)
        return session.scalar(query) or 0

    def _spent(self, session: Session, since: datetime) -> Decimal:
        """오늘 쓴 금액. 시간 초과처럼 사용량을 받지 못한 호출은 빠진다."""
        used = session.execute(
            select(
                func.coalesce(func.sum(ExtractionRun.input_tokens), 0),
                func.coalesce(func.sum(ExtractionRun.output_tokens), 0),
            ).where(ExtractionRun.created_at >= since, ExtractionRun.model == self.model)
        ).one()
        return self.price.cost(int(used[0]), int(used[1]))
