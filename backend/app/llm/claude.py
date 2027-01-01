"""Claude 호출. 재시도는 base.extract가 맡으므로 SDK의 재시도는 끈다."""

import base64
from decimal import Decimal
from typing import Literal

import anthropic
from anthropic.types import DocumentBlockParam, ImageBlockParam, MessageParam, OutputConfigParam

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

DEFAULT_MODEL = "claude-haiku-5-5"
TIMEOUT_SECONDS = 120.0

# https://platform.claude.com/docs/en/about-claude/pricing (2026-12-30 확인, 입력 10만 토큰 이하)
PRICES = {DEFAULT_MODEL: Price(input=Decimal("0.10"), output=Decimal("0.50"))}


IMAGE_TYPES: dict[str, Literal["image/jpeg", "image/png"]] = {
    "image/jpeg": "image/jpeg",
    "image/png": "image/png",
}


def _file_block(data: bytes, media_type: str) -> DocumentBlockParam | ImageBlockParam:
    encoded = base64.b64encode(data).decode("ascii")
    if media_type == PDF:
        return {
            "type": "document",
            "source": {"type": "base64", "media_type": "application/pdf", "data": encoded},
        }
    image_type = IMAGE_TYPES.get(media_type)
    if image_type is None:
        raise FatalLlmError(f"읽을 수 없는 파일 형식입니다: {media_type}")
    return {
        "type": "image",
        "source": {"type": "base64", "media_type": image_type, "data": encoded},
    }


class ClaudeClient:
    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_MODEL,
        *,
        base_url: str | None = None,
        timeout: float = TIMEOUT_SECONDS,
        max_input_tokens: int | None = None,
    ) -> None:
        """max_input_tokens를 정하면 보내기 전에 길이를 세고, 넘으면 읽지 않는다."""
        self._model = model
        self._max_input_tokens = max_input_tokens
        self._client = anthropic.Anthropic(
            api_key=api_key, base_url=base_url, timeout=timeout, max_retries=0
        )

    @property
    def model(self) -> str:
        return self._model

    def generate(self, data: bytes, media_type: str = PDF) -> LlmResponse:
        file = _file_block(data, media_type)
        messages: list[MessageParam] = [
            {"role": "user", "content": [file, {"type": "text", "text": USER_PROMPT}]}
        ]
        output_config: OutputConfigParam = {
            "effort": "low",
            "format": {"type": "json_schema", "schema": anthropic.transform_schema(RawDocument)},
        }
        try:
            if self._max_input_tokens is not None:
                counted = self._client.messages.count_tokens(
                    model=self._model,
                    system=SYSTEM_PROMPT,
                    messages=messages,
                    output_config=output_config,
                )
                if counted.input_tokens > self._max_input_tokens:
                    raise FatalLlmError("서류에 글자가 너무 많아 읽을 수 없습니다")
            message = self._client.messages.create(
                model=self._model,
                max_tokens=MAX_OUTPUT_TOKENS,
                system=SYSTEM_PROMPT,
                messages=messages,
                output_config=output_config,
            )
        except anthropic.APIConnectionError as error:
            raise TransientLlmError("Claude에 연결하지 못했거나 시간이 초과됐습니다") from error
        except anthropic.APIStatusError as error:
            text = f"Claude 오류 (HTTP {error.status_code})"
            if error.status_code in TRANSIENT_STATUS:
                raise TransientLlmError(text) from error
            raise FatalLlmError(text) from error
        except anthropic.APIError as error:
            raise FatalLlmError("Claude가 예상과 다른 형식으로 답했습니다") from error

        return LlmResponse(
            text="".join(block.text for block in message.content if block.type == "text"),
            complete=message.stop_reason == "end_turn",
            usage=Usage(
                input_tokens=message.usage.input_tokens, output_tokens=message.usage.output_tokens
            ),
            raw=message.model_dump(mode="json", exclude_none=True),
        )
