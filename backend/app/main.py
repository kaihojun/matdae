"""API 서버. 백그라운드 작업이 이 프로세스에서 돌므로 프로세스는 하나만 켠다."""

import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api import documents, reconciliations
from app.api.schemas import HealthOut
from app.config import AiMode, Settings, load_settings
from app.llm.base import LlmClient
from app.llm.claude import DEFAULT_MODEL, ClaudeClient
from app.llm.embeddings import GeminiEmbedder
from app.llm.practice import PracticeClient
from app.services import extraction, reconciliation
from app.services.errors import ConflictError, NotFoundError, UnfinishedError
from app.services.extraction import Extractor
from app.services.meaning import NO_KEY, PRACTICE, Meaning
from app.services.reconciliation import Reconciler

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
    return ClaudeClient(api_key, model)


def create_meaning(mode: AiMode) -> Meaning:
    if mode is AiMode.PRACTICE:
        return Meaning(None, PRACTICE)
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        return Meaning(None, NO_KEY)
    return Meaning(GeminiEmbedder(api_key, timeout=EMBEDDING_TIMEOUT).embed)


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
        app.state.extractor = Extractor(
            sessions, client or create_client(config.ai_mode), config.upload_dir
        )
        app.state.reconciler = Reconciler(sessions, meaning or create_meaning(config.ai_mode))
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
        yield
        engine.dispose()

    app = FastAPI(
        title="Matdae",
        description="발주서와 거래명세서를 읽고 비교하는 API",
        lifespan=lifespan,
    )
    for router in (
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

    @app.get("/api/health", tags=["서버"], summary="서버 상태")
    def health() -> HealthOut:
        return HealthOut(ai_mode=config.ai_mode)

    return app
