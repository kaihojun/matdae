"""모델과 무관한 추출 흐름. 호출, 재시도, 형식 확인을 맡는다."""

import time
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, Protocol

from pydantic import ValidationError

from app.core.parsing import NumberFormatError
from app.core.schema import ExtractedDocument, RawDocument, to_extracted

PDF = "application/pdf"
MAX_ATTEMPTS = 3
MAX_FORMAT_RETRIES = 1
RETRY_DELAYS = (2.0, 8.0)
TRANSIENT_STATUS = frozenset({408, 429, 500, 502, 503, 504, 529})
MAX_OUTPUT_TOKENS = 8192
"""생각에 쓰는 토큰을 포함한 상한. 비용의 상한이기도 하다."""


class LlmError(Exception):
    """AI 호출 실패."""


class TransientLlmError(LlmError):
    """시간 초과, 사용량 제한, 서버 오류처럼 다시 시도할 만한 실패."""


class FatalLlmError(LlmError):
    """인증 오류나 잘못된 요청처럼 다시 시도해도 같은 실패."""


@dataclass(frozen=True)
class Price:
    """100만 토큰당 달러."""

    input: Decimal
    output: Decimal

    def cost(self, input_tokens: int, output_tokens: int) -> Decimal:
        return (self.input * input_tokens + self.output * output_tokens) / 1_000_000


@dataclass(frozen=True)
class Usage:
    input_tokens: int
    output_tokens: int
    """생각에 쓴 토큰을 포함한다."""


@dataclass(frozen=True)
class LlmResponse:
    text: str
    complete: bool
    """답이 끝까지 나왔는지. 출력 상한에 걸려 잘리면 False."""
    usage: Usage
    raw: dict[str, Any]
    """저장용 원본 응답."""


class LlmClient(Protocol):
    @property
    def model(self) -> str: ...

    def generate(self, data: bytes, media_type: str = PDF) -> LlmResponse:
        """한 번만 호출한다. 실패하면 TransientLlmError나 FatalLlmError를 낸다."""
        ...


@dataclass(frozen=True)
class Attempt:
    seconds: float
    response: LlmResponse | None
    error: str | None


class ExtractionError(Exception):
    """추출 실패. 비용을 놓치지 않도록 그때까지의 시도를 함께 담는다."""

    def __init__(self, message: str, attempts: tuple[Attempt, ...]) -> None:
        super().__init__(message)
        self.attempts = attempts


@dataclass(frozen=True)
class ExtractionResult:
    document: ExtractedDocument
    response: LlmResponse
    attempts: tuple[Attempt, ...]


def parse_response(response: LlmResponse) -> ExtractedDocument:
    """응답을 스키마로 확인한다. 맞지 않으면 ValueError 계열 오류를 낸다."""
    if not response.complete:
        raise ValueError("응답이 끝까지 나오지 않았습니다")
    return to_extracted(RawDocument.model_validate_json(response.text))


def _describe(error: ValueError) -> str:
    if isinstance(error, ValidationError):
        places = sorted({".".join(map(str, item["loc"])) or "(전체)" for item in error.errors()})
        return f"스키마와 맞지 않습니다: {', '.join(places)}"
    if isinstance(error, NumberFormatError):
        return str(error)
    return f"형식 오류: {error}"


def extract(
    client: LlmClient,
    data: bytes,
    media_type: str = PDF,
    sleep: Callable[[float], None] = time.sleep,
) -> ExtractionResult:
    """일시적인 오류는 모두 합쳐 3회까지, 형식 오류는 1회만 다시 시도한다."""
    attempts: list[Attempt] = []
    format_errors = 0
    while True:
        started = time.perf_counter()
        response: LlmResponse | None = None
        try:
            response = client.generate(data, media_type)
            document = parse_response(response)
        except TransientLlmError as error:
            message, retry = str(error), True
        except FatalLlmError as error:
            message, retry = str(error), False
        except ValueError as error:
            format_errors += 1
            message, retry = _describe(error), format_errors <= MAX_FORMAT_RETRIES
        else:
            attempts.append(Attempt(time.perf_counter() - started, response, None))
            return ExtractionResult(document, response, tuple(attempts))

        attempts.append(Attempt(time.perf_counter() - started, response, message))
        if not retry or len(attempts) >= MAX_ATTEMPTS:
            raise ExtractionError(message, tuple(attempts))
        if response is None:
            sleep(RETRY_DELAYS[len(attempts) - 1])
