"""재시도와 형식 확인. 가짜 클라이언트를 쓴다."""

import json
from typing import Any

import pytest

from app.llm.base import (
    PDF,
    ExtractionError,
    ExtractionResult,
    FatalLlmError,
    LlmResponse,
    TransientLlmError,
    Usage,
    extract,
)


def reply(text: str, complete: bool = True) -> LlmResponse:
    return LlmResponse(text, complete, Usage(10, 20), {})


class FakeClient:
    model = "fake"

    def __init__(self, *outcomes: LlmResponse | Exception) -> None:
        self.outcomes = list(outcomes)
        self.calls = 0

    def generate(self, data: bytes, media_type: str = PDF) -> LlmResponse:
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def run(client: FakeClient) -> tuple[ExtractionResult, list[float]]:
    waits: list[float] = []
    return extract(client, b"%PDF-", sleep=waits.append), waits


def test_success_on_first_try(raw_order: dict[str, Any]) -> None:
    client = FakeClient(reply(json.dumps(raw_order)))
    result, waits = run(client)
    assert len(result.document.lines) == 4
    assert (client.calls, waits) == (1, [])


def test_transient_error_is_retried_with_wait(raw_order: dict[str, Any]) -> None:
    error = TransientLlmError("429")
    result, waits = run(FakeClient(error, error, reply(json.dumps(raw_order))))
    assert [attempt.error for attempt in result.attempts] == ["429", "429", None]
    assert waits == [2.0, 8.0]


def test_transient_error_stops_after_three_tries() -> None:
    client = FakeClient(*[TransientLlmError("503")] * 5)
    with pytest.raises(ExtractionError, match="503"):
        run(client)
    assert client.calls == 3


def test_fatal_error_is_not_retried() -> None:
    client = FakeClient(FatalLlmError("401"), reply("{}"))
    with pytest.raises(ExtractionError, match="401"):
        run(client)
    assert client.calls == 1


@pytest.mark.parametrize("text", ["", "표를 읽었습니다", "{}", "[]"])
def test_bad_format_is_retried_once(text: str) -> None:
    client = FakeClient(*[reply(text)] * 5)
    with pytest.raises(ExtractionError) as caught:
        run(client)
    assert client.calls == 2
    assert all(attempt.response is not None for attempt in caught.value.attempts)


def test_unreadable_number_is_format_error(raw_order: dict[str, Any]) -> None:
    good = json.dumps(raw_order)
    raw_order["lines"][0]["quantity"] = "백 개"
    result, _ = run(FakeClient(reply(json.dumps(raw_order)), reply(good)))
    assert result.attempts[0].error == "숫자로 읽을 수 없습니다: '백 개'"


def test_truncated_response_is_rejected(raw_order: dict[str, Any]) -> None:
    text = json.dumps(raw_order)
    result, _ = run(FakeClient(reply(text, complete=False), reply(text)))
    assert len(result.attempts) == 2


def test_mixed_errors_never_exceed_three_calls() -> None:
    client = FakeClient(
        TransientLlmError("503"), reply("{}"), TransientLlmError("503"), reply("{}")
    )
    with pytest.raises(ExtractionError):
        run(client)
    assert client.calls == 3
