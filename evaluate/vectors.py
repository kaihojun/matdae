"""품목명 임베딩을 저장하고 연결에 쓴다. AI를 호출하지 않는다."""

import json
from collections.abc import Callable
from pathlib import Path

from app.core.matching import MEANING_AUTO_THRESHOLD, MEANING_CANDIDATE_THRESHOLD, Fallback
from app.core.specs import ParsedItem
from app.llm.embeddings import DIMENSIONS, EMBEDDING_MODEL, Vector, cosine

CACHE = Path(__file__).parent / "embeddings" / f"{EMBEDDING_MODEL}_{DIMENSIONS}.json"


def load_vectors(path: Path = CACHE) -> dict[str, Vector]:
    vectors: dict[str, Vector] = (
        json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    )
    return vectors


def save_vectors(path: Path, vectors: dict[str, Vector]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # 한 줄에 품목명 하나씩 적는다
    rows = [
        f"{json.dumps(name, ensure_ascii=False)}: {json.dumps([round(x, 6) for x in vector])}"
        for name, vector in sorted(vectors.items())
    ]
    path.write_text("{\n" + ",\n".join(rows) + "\n}\n", encoding="utf-8", newline="\n")


def meaning(vectors: dict[str, Vector]) -> Callable[[ParsedItem, ParsedItem], float]:
    return lambda a, b: cosine(vectors[a.name], vectors[b.name])


def by_meaning(
    vectors: dict[str, Vector],
    auto: float = MEANING_AUTO_THRESHOLD,
    candidate: float = MEANING_CANDIDATE_THRESHOLD,
) -> Fallback:
    return Fallback(meaning(vectors), auto, min(auto, candidate))
