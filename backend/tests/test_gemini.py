"""진짜 SDK를 로컬 가짜 서버에 연결해 요청 내용과 오류 분류를 확인한다."""

import base64
from collections.abc import Iterator

import pytest
from fake_server import FakeServer, serve

from app.llm.base import MAX_OUTPUT_TOKENS, FatalLlmError, TransientLlmError
from app.llm.gemini import GeminiClient


@pytest.fixture
def server() -> Iterator[FakeServer]:
    reply = {
        "id": "fake",
        "object": "interaction",
        "model": "gemini-3.8-flash",
        "status": "completed",
        "created": "2026-12-30T00:00:00Z",
        "updated": "2026-12-30T00:00:00Z",
        "steps": [{"type": "model_output", "content": [{"type": "text", "text": "{}"}]}],
        "usage": {"total_input_tokens": 10, "total_output_tokens": 5, "total_thought_tokens": 7},
    }
    with serve(reply) as fake:
        yield fake


def client(server: FakeServer, timeout: float = 10.0) -> GeminiClient:
    return GeminiClient("fake-key", base_url=server.url, timeout=timeout)


def test_request_and_response(server: FakeServer) -> None:
    response = client(server).generate(b"%PDF-1.4")
    [request] = server.requests
    document = request["input"][0]["content"][0]
    assert base64.b64decode(document["data"]) == b"%PDF-1.4"
    assert document["mime_type"] == "application/pdf"
    assert request["store"] is False
    assert request["generation_config"]["max_output_tokens"] == MAX_OUTPUT_TOKENS
    assert "lines" in request["response_format"]["schema"]["properties"]
    assert (response.text, response.complete) == ("{}", True)
    assert (response.usage.input_tokens, response.usage.output_tokens) == (10, 12)


def test_incomplete_response(server: FakeServer) -> None:
    server.reply["status"] = "incomplete"
    assert client(server).generate(b"%PDF-").complete is False


@pytest.mark.parametrize("status", [429, 500, 503])
def test_transient_status(server: FakeServer, status: int) -> None:
    server.status = status
    with pytest.raises(TransientLlmError, match=str(status)):
        client(server).generate(b"%PDF-")
    assert len(server.requests) == 1, "SDK가 따로 재시도하면 안 된다"


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_fatal_status(server: FakeServer, status: int) -> None:
    server.status = status
    with pytest.raises(FatalLlmError, match=str(status)):
        client(server).generate(b"%PDF-")


def test_timeout(server: FakeServer) -> None:
    server.delay = 1.0
    with pytest.raises(TransientLlmError):
        client(server, timeout=0.2).generate(b"%PDF-")
    assert len(server.requests) == 1
