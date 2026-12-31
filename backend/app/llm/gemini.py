"""Gemini 호출. 재시도는 base.extract가 맡으므로 SDK의 재시도는 끈다."""

import base64
from decimal import Decimal

from google import genai
from google.genai import types

# Interactions API의 오류는 google.genai.errors에 없고 이 비공개 모듈에만 있다 (3.12.0 확인).
# SDK를 올릴 때 test_gemini.py가 깨지는지 확인한다.
from google.genai._interactions_errors import APIConnectionError, APIError
from google.genai.interactions import Interaction

from app.core.schema import RawDocument
from app.llm.base import (
    MAX_OUTPUT_TOKENS,
    PDF,
    TRANSIENT_STATUS,
    FatalLlmError,
    LlmResponse,
    Price,
    TransientLlmError,
    Usage,
)
from app.llm.prompts import SYSTEM_PROMPT, USER_PROMPT

DEFAULT_MODEL = "gemini-3.8-flash"
TIMEOUT_SECONDS = 240.0


# https://ai.google.dev/gemini-api/docs/pricing (2026-12-30 확인, 2027-01-01부터의 유료 요금)
# 2026-12-31까지는 절반이지만 적게 어림하지 않도록 높은 쪽을 쓴다.
PRICES = {DEFAULT_MODEL: Price(input=Decimal("1.50"), output=Decimal("7.50"))}


class GeminiClient:
    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_MODEL,
        *,
        base_url: str | None = None,
        timeout: float = TIMEOUT_SECONDS,
    ) -> None:
        self._model = model
        self._timeout = timeout
        self._client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                base_url=base_url, retry_options=types.HttpRetryOptions(attempts=1)
            ),
        )

    @property
    def model(self) -> str:
        return self._model

    def generate(self, data: bytes, media_type: str = PDF) -> LlmResponse:
        if media_type != PDF:
            raise FatalLlmError("Gemini로는 PDF만 읽습니다")
        try:
            interaction = self._client.interactions.create(
                model=self._model,
                system_instruction=SYSTEM_PROMPT,
                input=[
                    {
                        "type": "document",
                        "data": base64.b64encode(data).decode("ascii"),
                        "mime_type": "application/pdf",
                    },
                    {"type": "text", "text": USER_PROMPT},
                ],
                response_format={
                    "type": "text",
                    "mime_type": "application/json",
                    "schema": RawDocument.model_json_schema(),
                },
                generation_config={
                    "thinking_level": "low",
                    "max_output_tokens": MAX_OUTPUT_TOKENS,
                },
                store=False,
                automatic_continuation=False,
                timeout=self._timeout,
            )
        except APIConnectionError as error:
            raise TransientLlmError("Gemini에 연결하지 못했거나 시간이 초과됐습니다") from error
        except APIError as error:
            status = getattr(error, "status_code", None)
            message = f"Gemini 오류 (HTTP {status})"
            if status in TRANSIENT_STATUS:
                raise TransientLlmError(message) from error
            raise FatalLlmError(message) from error

        if not isinstance(interaction, Interaction):
            raise FatalLlmError("Gemini가 예상과 다른 형식으로 답했습니다")
        usage = interaction.usage
        return LlmResponse(
            text=interaction.output_text or "",
            complete=interaction.status == "completed",
            usage=Usage(
                input_tokens=(usage.total_input_tokens or 0) if usage else 0,
                output_tokens=(
                    (usage.total_output_tokens or 0) + (usage.total_thought_tokens or 0)
                    if usage
                    else 0
                ),
            ),
            raw=interaction.model_dump(mode="json", exclude_none=True),
        )
