"""품목명을 뜻을 나타내는 숫자 목록(임베딩)으로 바꾼다."""

import math
from collections.abc import Sequence
from decimal import Decimal

# google-genai가 함께 설치하는 라이브러리다. 연결 오류는 SDK가 감싸지 않고 그대로 낸다 (3.12.0 확인)
import httpx2
from google import genai
from google.genai import errors, types

from app.llm.base import TRANSIENT_STATUS, FatalLlmError, Price, TransientLlmError

EMBEDDING_MODEL = "gemini-embedding-2"
DIMENSIONS = 768
BATCH_SIZE = 50
TIMEOUT_SECONDS = 60.0
# 이 모델은 task_type을 받지 않아 할 일을 글 앞에 적는다
# https://ai.google.dev/gemini-api/docs/embeddings (2026-12-30 확인)
_PREFIX = "task: sentence similarity | query: "

# https://ai.google.dev/gemini-api/docs/pricing (2026-12-30, 요금표를 요약으로만 확인)
EMBEDDING_PRICE = Price(input=Decimal("0.20"), output=Decimal(0))

Vector = list[float]


class GeminiEmbedder:
    def __init__(
        self, api_key: str, *, base_url: str | None = None, timeout: float = TIMEOUT_SECONDS
    ) -> None:
        self._client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                base_url=base_url,
                timeout=int(timeout * 1000),
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )

    def embed(self, texts: Sequence[str]) -> list[Vector]:
        """글마다 벡터 하나씩 돌려준다. 재시도하지 않는다."""
        vectors: list[Vector] = []
        for start in range(0, len(texts), BATCH_SIZE):
            vectors += self._embed_batch(texts[start : start + BATCH_SIZE])
        return vectors

    def _embed_batch(self, texts: Sequence[str]) -> list[Vector]:
        # 문자열 목록으로 보내면 모두 합친 벡터 하나만 나온다. 글마다 Content로 나눠야 한다
        contents: list[types.ContentUnion] = [
            types.Content(parts=[types.Part.from_text(text=_PREFIX + text)]) for text in texts
        ]
        try:
            response = self._client.models.embed_content(
                model=EMBEDDING_MODEL,
                contents=contents,
                config=types.EmbedContentConfig(output_dimensionality=DIMENSIONS),
            )
        except errors.APIError as error:
            message = f"Gemini 임베딩 오류 (HTTP {error.code})"
            if error.code in TRANSIENT_STATUS:
                raise TransientLlmError(message) from error
            raise FatalLlmError(message) from error
        except httpx2.HTTPError as error:
            raise TransientLlmError("Gemini에 연결하지 못했거나 시간이 초과됐습니다") from error
        vectors = [item.values or [] for item in response.embeddings or []]
        if len(vectors) != len(texts) or any(len(v) != DIMENSIONS for v in vectors):
            raise FatalLlmError("임베딩의 개수나 크기가 요청과 다릅니다")
        return vectors


def cosine(left: Vector, right: Vector) -> float:
    dot = sum(a * b for a, b in zip(left, right, strict=True))
    return dot / (math.hypot(*left) * math.hypot(*right))
