"""하루 사용량 제한. 실제 PostgreSQL과 가짜 AI를 쓴다."""

from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from conftest import VISITOR
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, update
from sqlalchemy.orm import Session, sessionmaker
from test_api_documents import FakeClient, upload
from test_files import pdf

from app.config import AiMode, Limits, Settings, load_settings
from app.core.schema import DocumentType
from app.db.models import Document, DocumentStatus, ExtractionRun, UsageEvent, UsageKind
from app.llm.base import FatalLlmError
from app.llm.claude import DEFAULT_MODEL, PRICES
from app.llm.embeddings import Vector
from app.main import create_app, limit_meaning
from app.services.errors import LimitError
from app.services.meaning import Meaning
from app.services.usage import KOREA, UsageLimiter, today, visitor_key, worst_cost

PRICE = PRICES[DEFAULT_MODEL]
LARGE = Limits(reads=100, visitor_reads=100, cost=Decimal(10), meanings=100)
Make = Callable[[Limits], UsageLimiter]


@pytest.fixture
def make(clean_engine: Engine) -> Make:
    sessions = sessionmaker(clean_engine, expire_on_commit=False)
    return lambda limits: UsageLimiter(sessions, limits, DEFAULT_MODEL, PRICE, b"secret")


def read(limiter: UsageLimiter, address: str = "203.0.113.1") -> str | None:
    """거절하면 이유를 돌려준다."""
    with limiter.sessions() as session:
        try:
            limiter.start_read(session, address)
        except LimitError as error:
            return str(error)
        session.commit()
        return None


def add_document(limiter: UsageLimiter, status: DocumentStatus, *runs: ExtractionRun) -> None:
    with limiter.sessions.begin() as session:
        number = session.scalar(select(func.count()).select_from(Document))
        session.add(
            Document(
                doc_type=DocumentType.PURCHASE_ORDER,
                status=status,
                original_name="a.pdf",
                stored_name=f"{number}.pdf",
                content_type="application/pdf",
                runs=list(runs),
            )
        )


def run(model: str = DEFAULT_MODEL, created_at: datetime | None = None) -> ExtractionRun:
    """$0.10짜리 호출."""
    return ExtractionRun(
        model=model,
        prompt_version="v3",
        input_tokens=1_000_000,
        output_tokens=0,
        seconds=1.0,
        created_at=created_at or datetime.now(KOREA),
    )


def test_visitor_then_total_limit(make: Make) -> None:
    limiter = make(Limits(reads=3, visitor_reads=2, cost=Decimal(10)))
    assert [read(limiter), read(limiter)] == [None, None]
    assert "한 사람이 하루에 읽을 수 있는 2장" in (read(limiter) or "")
    assert read(limiter, "203.0.113.2") is None
    assert "오늘 읽을 수 있는 서류" in (read(limiter, "203.0.113.3") or "")
    # 서버를 다시 켜도 이어서 센다
    assert read(make(limiter.limits), "203.0.113.3") is not None


def test_simultaneous_requests_stop_at_limit(make: Make) -> None:
    limiter = make(Limits(reads=3, visitor_reads=100, cost=Decimal(10)))
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda _: read(limiter), range(12)))
    assert results.count(None) == 3


def test_new_day_starts_over_and_forgets_visitors(make: Make) -> None:
    limiter = make(Limits(reads=1, visitor_reads=1, cost=Decimal("0.05")))
    add_document(limiter, DocumentStatus.EXTRACTED, run(created_at=today() - timedelta(seconds=1)))
    assert read(limiter) is None
    with limiter.sessions.begin() as session:
        session.execute(update(UsageEvent).values(created_at=today()))
    assert read(limiter) is not None  # 자정 정각은 오늘이다
    with limiter.sessions.begin() as session:
        session.execute(update(UsageEvent).values(created_at=today() - timedelta(seconds=1)))
    assert read(limiter) is None
    with limiter.sessions() as session:
        visitors = session.scalars(select(UsageEvent.visitor).order_by(UsageEvent.id)).all()
    assert visitors[0] is None and visitors[1] is not None
    assert today().utcoffset() == timedelta(hours=9) and today().hour == 0


def test_cost_limit_counts_only_real_calls(make: Make) -> None:
    limiter = make(Limits(reads=100, visitor_reads=100, cost=Decimal("0.10")))
    add_document(limiter, DocumentStatus.EXTRACTED, run(f"practice:{DEFAULT_MODEL}"))
    assert read(limiter) is None
    add_document(limiter, DocumentStatus.EXTRACTED, run())
    assert "AI 요금을 모두 썼습니다" in (read(limiter) or "")


def test_cost_limit_reserves_for_documents_being_read(make: Make) -> None:
    worst = worst_cost(PRICE)
    limiter = make(Limits(reads=100, visitor_reads=100, cost=worst * 2))
    add_document(limiter, DocumentStatus.PROCESSING)
    assert read(limiter) is None
    add_document(limiter, DocumentStatus.PROCESSING)
    assert "지금 읽는 서류가 많습니다" in (read(limiter) or "")
    assert worst == Decimal("0.024288")


def test_meaning_limit_falls_back(make: Make) -> None:
    sent: list[Sequence[str]] = []

    def embed(names: Sequence[str]) -> list[Vector]:
        sent.append(names)
        return [[1.0] for _ in names]

    embedder = limit_meaning(Meaning(embed), make(Limits(meanings=1))).embed
    assert embedder is not None and embedder(["볼트"]) == [[1.0]]
    with pytest.raises(FatalLlmError, match="횟수를 모두 썼습니다"):
        embedder(["너트"])
    assert sent == [["볼트"]]


def test_visitor_key() -> None:
    def key(address: str) -> str:
        return visitor_key(b"secret", address)

    assert len(key("203.0.113.1")) == 64 and "203.0" not in key("203.0.113.1")
    assert key("203.0.113.1") == key("::ffff:203.0.113.1") != key("203.0.113.2")
    # IPv6는 한 집이 같은 앞부분을 쓴다
    assert key("2001:db8::1") == key("2001:db8::ffff") != key("2001:db8:0:1::1")
    assert key("") == key("203.0.113.1, 10.0.0.1") == key("unknown")
    assert visitor_key(b"other", "203.0.113.1") != key("203.0.113.1")


Start = Callable[..., TestClient]


@pytest.fixture
def start(clean_engine: Engine, tmp_path: Path) -> Iterator[Start]:
    opened: list[TestClient] = []

    def run(client: FakeClient, limits: Limits, header: str | None = None) -> TestClient:
        client.model = DEFAULT_MODEL
        url = clean_engine.url.render_as_string(hide_password=False)
        settings = Settings(url, tmp_path / "uploads", AiMode.LIVE, limits, header)
        api = TestClient(create_app(settings, client, Meaning(None)), cookies=VISITOR)
        api.__enter__()
        opened.append(api)
        return api

    yield run
    for api in opened:
        api.__exit__(None, None, None)


def test_refused_upload_leaves_nothing(
    start: Start, clean_engine: Engine, tmp_path: Path, raw_order: dict[str, Any]
) -> None:
    client = FakeClient(FatalLlmError("Claude 오류"), raw_order)
    api = start(client, Limits(reads=1, visitor_reads=1, cost=Decimal(1)))
    assert upload(api, b"MZ", "a.pdf").status_code == 415  # 받지 않은 파일은 세지 않는다
    assert upload(api, pdf()).status_code == 202
    refused = upload(api, pdf())
    assert refused.status_code == 429 and "모두 읽었습니다" in refused.json()["detail"]
    # 다시 읽기도 한 장으로 센다. 거절하면 실패 상태와 이유가 그대로 남는다
    assert api.post("/api/documents/1/retry").status_code == 429
    found = api.get("/api/documents/1").json()
    assert (found["status"], found["error"]) == ("FAILED", "Claude 오류")
    assert len(client.received) == 1
    assert len(list((tmp_path / "uploads").glob("*.pdf"))) == 1
    with Session(clean_engine) as session:
        assert session.scalar(select(func.count()).select_from(Document)) == 1
        assert session.scalars(select(UsageEvent.kind)).all() == [UsageKind.READ]


def test_visitor_address_comes_from_chosen_header(start: Start, raw_order: dict[str, Any]) -> None:
    def send(api: TestClient, address: str) -> int:
        files = {"file": ("a.pdf", pdf())}
        headers = {"X-Real-IP": address}
        data = {"doc_type": "purchase_order"}
        return api.post("/api/documents", data=data, files=files, headers=headers).status_code

    limits = Limits(reads=100, visitor_reads=1, cost=Decimal(1))
    trusting = start(FakeClient(raw_order, raw_order), limits, "X-Real-IP")
    codes = [send(trusting, f"203.0.113.{number}") for number in (1, 2, 1)]
    assert codes == [202, 202, 429]
    # 정하지 않으면 헤더를 믿지 않는다. 주소를 꾸며 보내도 같은 사람이다
    plain = start(FakeClient(raw_order), limits)
    assert [send(plain, f"203.0.113.{number}") for number in (3, 4)] == [202, 429]


def test_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    assert load_settings().limits is None  # 연습 모드는 세지 않는다
    monkeypatch.setenv("AI_MODE", "live")
    assert load_settings().limits == Limits(40, 10, Decimal("0.10"), 100)
    monkeypatch.setenv("DAILY_READS", "0")
    monkeypatch.setenv("DAILY_AI_USD", "0.5")
    monkeypatch.setenv("VISITOR_HEADER", "X-Real-IP")
    changed = load_settings()
    assert changed.limits == Limits(0, 10, Decimal("0.5"), 100)
    assert changed.visitor_header == "X-Real-IP"
    for name, value in (("DAILY_READS", "1.5"), ("DAILY_AI_USD", "-1"), ("DAILY_AI_USD", "NaN")):
        with monkeypatch.context() as patch:
            patch.setenv(name, value)
            with pytest.raises(ValueError, match=name):
                load_settings()


def test_unknown_price_does_not_start(clean_engine: Engine, tmp_path: Path) -> None:
    url = clean_engine.url.render_as_string(hide_password=False)
    settings = Settings(url, tmp_path, AiMode.LIVE, LARGE)
    with pytest.raises(ValueError, match="요금을 몰라"):
        TestClient(create_app(settings, FakeClient(), Meaning(None))).__enter__()
