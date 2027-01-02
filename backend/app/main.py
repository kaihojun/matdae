"""API 서버. 백그라운드 작업이 이 프로세스에서 돌므로 프로세스는 하나만 켠다."""

import logging
import os
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.api import documents, reconciliations, visitors
from app.api.schemas import HealthOut
from app.config import AiMode, Settings, load_settings
from app.llm.base import LlmClient
from app.llm.claude import DEFAULT_MODEL, PRICES, ClaudeClient
from app.llm.embeddings import GeminiEmbedder, Vector
from app.llm.practice import PracticeClient
from app.services import extraction, reconciliation
from app.services.errors import ConflictError, LimitError, NotFoundError, UnfinishedError
from app.services.extraction import Extractor
from app.services.meaning import NO_KEY, PRACTICE, Meaning
from app.services.reconciliation import Reconciler
from app.services.slack import Slack
from app.services.usage import MAX_INPUT_TOKENS, UsageLimiter, load_secret

logger = logging.getLogger("uvicorn.error")
EMBEDDING_TIMEOUT = 20.0
"""담당자가 화면에서 기다리는 요청도 있어 평가 때보다 짧게 둔다."""


def create_client(mode: AiMode) -> LlmClient:
    if mode is AiMode.PRACTICE:
        return PracticeClient()
    model = os.environ.get("EXTRACTION_MODEL") or DEFAULT_MODEL
    if not model.startswith("claude-"):
        raise ValueError(f"서버는 Claude 모델만 씁니다: {model}")
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise ValueError("ANTHROPIC_API_KEY가 없습니다. .env에 넣어 주세요")
    return ClaudeClient(api_key, model, max_input_tokens=MAX_INPUT_TOKENS)


def create_meaning(mode: AiMode) -> Meaning:
    if mode is AiMode.PRACTICE:
        return Meaning(None, PRACTICE)
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        return Meaning(None, NO_KEY)
    return Meaning(GeminiEmbedder(api_key, timeout=EMBEDDING_TIMEOUT).embed)


def create_limiter(
    settings: Settings, sessions: sessionmaker[Session], model: str
) -> UsageLimiter | None:
    if settings.limits is None:
        return None
    price = PRICES.get(model)
    if price is None:
        raise ValueError(f"요금을 몰라 하루 한도를 지킬 수 없는 모델입니다: {model}")
    secret = load_secret(settings.upload_dir)
    return UsageLimiter(sessions, settings.limits, model, price, secret)


def limit_meaning(meaning: Meaning, limiter: UsageLimiter | None) -> Meaning:
    embed = meaning.embed
    if embed is None or limiter is None:
        return meaning

    def limited(names: Sequence[str]) -> list[Vector]:
        limiter.start_meaning()
        return embed(names)

    return Meaning(limited)


def create_app(
    settings: Settings | None = None,
    client: LlmClient | None = None,
    meaning: Meaning | None = None,
) -> FastAPI:
    config = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_engine(config.database_url, pool_pre_ping=True)
        sessions = sessionmaker(engine, expire_on_commit=False)
        reader = client or create_client(config.ai_mode)
        limiter = create_limiter(config, sessions, reader.model)
        app.state.limiter = limiter
        app.state.visitor_header = config.visitor_header
        app.state.extractor = Extractor(sessions, reader, config.upload_dir)
        app.state.reconciler = Reconciler(
            sessions,
            limit_meaning(meaning or create_meaning(config.ai_mode), limiter),
            Slack(config.slack_webhook_url, config.public_url)
            if config.slack_webhook_url
            else None,
        )
        with sessions.begin() as session:
            documents_stopped = extraction.fail_interrupted(session)
            reconciliations_stopped = reconciliation.fail_interrupted(session)
        if documents_stopped or reconciliations_stopped:
            logger.warning(
                "처리 중에 멈춘 서류 %s건, 대조 %s건을 실패로 바꿨습니다",
                documents_stopped,
                reconciliations_stopped,
            )
        logger.info("서류 읽기: %s", config.ai_mode)
        logger.info("Slack 알림: %s", "켜짐" if config.slack_webhook_url else "꺼짐")
        yield
        engine.dispose()

    app = FastAPI(
        title="Matdae",
        description="발주서와 거래명세서를 읽고 비교하는 API",
        lifespan=lifespan,
    )
    app.state.cookie_secure = config.cookie_secure
    for router in (
        visitors.router,
        documents.router,
        documents.lines,
        reconciliations.router,
        reconciliations.lines,
    ):
        app.include_router(router)

    @app.exception_handler(NotFoundError)
    def not_found(request: Request, error: NotFoundError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, 404)

    @app.exception_handler(ConflictError)
    def conflict(request: Request, error: ConflictError) -> JSONResponse:
        content: dict[str, object] = {"detail": str(error)}
        if isinstance(error, UnfinishedError):
            content["line_ids"] = error.line_ids
        return JSONResponse(content, 409)

    @app.exception_handler(LimitError)
    def limited(request: Request, error: LimitError) -> JSONResponse:
        return JSONResponse({"detail": str(error)}, 429)

    @app.get("/api/health", tags=["서버"], summary="서버 상태")
    def health() -> HealthOut:
        return HealthOut(ai_mode=config.ai_mode)

    return app
