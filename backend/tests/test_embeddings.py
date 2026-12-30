"""진짜 SDK를 로컬 가짜 서버에 연결해 임베딩 요청을 확인한다."""

from collections.abc import Iterator

import pytest
from fake_server import FakeServer, serve

from app.llm.base import FatalLlmError, TransientLlmError
from app.llm.embeddings import DIMENSIONS, GeminiEmbedder, cosine


@pytest.fixture
def server() -> Iterator[FakeServer]:
    vectors = [{"values": [float(n)] * DIMENSIONS} for n in (1, 2)]
    with serve({"embeddings": vectors}) as fake:
        yield fake


def embedder(server: FakeServer) -> GeminiEmbedder:
    return GeminiEmbedder("fake-key", base_url=server.url, timeout=10.0)


def test_each_name_gets_its_own_vector(server: FakeServer) -> None:
    vectors = embedder(server).embed(["볼트", "너트"])
    assert [vector[0] for vector in vectors] == [1.0, 2.0]
    [body] = server.requests
    texts = [request["content"]["parts"][0]["text"] for request in body["requests"]]
    assert texts == [f"task: sentence similarity | query: {name}" for name in ("볼트", "너트")]


def test_merged_vector_is_rejected(server: FakeServer) -> None:
    """이름 3개를 보냈는데 2개만 오면 다른 이름의 벡터를 쓰게 되므로 멈춘다."""
    with pytest.raises(FatalLlmError, match="개수"):
        embedder(server).embed(["볼트", "너트", "와셔"])


@pytest.mark.parametrize(("status", "kind"), [(503, TransientLlmError), (403, FatalLlmError)])
def test_errors(server: FakeServer, status: int, kind: type[Exception]) -> None:
    server.status = status
    with pytest.raises(kind, match=str(status)):
        embedder(server).embed(["볼트"])
    assert len(server.requests) == 1, "SDK가 따로 재시도하면 안 된다"


def test_timeout(server: FakeServer) -> None:
    server.delay = 1.0
    with pytest.raises(TransientLlmError, match="시간"):
        GeminiEmbedder("fake-key", base_url=server.url, timeout=0.2).embed(["볼트"])


def test_cosine() -> None:
    assert cosine([1.0, 0.0], [2.0, 0.0]) == pytest.approx(1.0)
    assert cosine([1.0, 0.0], [0.0, 3.0]) == pytest.approx(0.0)
