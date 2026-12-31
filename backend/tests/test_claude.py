"""진짜 SDK를 로컬 가짜 서버에 연결해 요청 내용과 오류 분류를 확인한다."""

import base64
from collections.abc import Iterator

import pytest
from fake_server import FakeServer, serve

from app.llm.base import MAX_OUTPUT_TOKENS, FatalLlmError, TransientLlmError
from app.llm.claude import ClaudeClient


@pytest.fixture
def server() -> Iterator[FakeServer]:
    reply = {
        "id": "fake",
        "type": "message",
        "role": "assistant",
        "model": "claude-haiku-5-5",
        "content": [
            {"type": "thinking", "thinking": "", "signature": "fake"},
            {"type": "text", "text": "{}"},
        ],
        "stop_reason": "end_turn",
        "stop_sequence": None,
        "usage": {"input_tokens": 10, "output_tokens": 12},
    }
    with serve(reply) as fake:
        yield fake


def client(server: FakeServer, timeout: float = 10.0) -> ClaudeClient:
    return ClaudeClient("fake-key", base_url=server.url, timeout=timeout)


def test_request_and_response(server: FakeServer) -> None:
    response = client(server).generate(b"%PDF-1.4")
    [request] = server.requests
    source = request["messages"][0]["content"][0]["source"]
    assert base64.b64decode(source["data"]) == b"%PDF-1.4"
    assert source["media_type"] == "application/pdf"
    assert request["max_tokens"] == MAX_OUTPUT_TOKENS
    assert "lines" in request["output_config"]["format"]["schema"]["properties"]
    assert (response.text, response.complete) == ("{}", True)
    assert (response.usage.input_tokens, response.usage.output_tokens) == (10, 12)


@pytest.mark.parametrize("media_type", ["image/jpeg", "image/png"])
def test_photo_is_sent_as_image(server: FakeServer, media_type: str) -> None:
    client(server).generate(b"photo", media_type)
    [file, prompt] = server.requests[0]["messages"][0]["content"]
    assert (file["type"], file["source"]["media_type"]) == ("image", media_type)
    assert base64.b64decode(file["source"]["data"]) == b"photo"
    assert prompt["type"] == "text"


def test_unknown_file_is_not_sent(server: FakeServer) -> None:
    with pytest.raises(FatalLlmError, match="형식"):
        client(server).generate(b"GIF89a", "image/gif")
    assert server.requests == []


@pytest.mark.parametrize("reason", ["max_tokens", "refusal"])
def test_unfinished_response(server: FakeServer, reason: str) -> None:
    server.reply["stop_reason"] = reason
    assert client(server).generate(b"%PDF-").complete is False


@pytest.mark.parametrize("status", [429, 500, 529])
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
