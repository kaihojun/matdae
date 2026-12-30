"""개발용 품목명의 임베딩을 받아 저장하고, 규칙만 쓴 연결과 비교한다.

저장소 폴더에서 실행한다: uv run --project backend python evaluate/embed.py
저장된 임베딩이 없으면 예상 비용만 보여준다. 실제로 호출하려면 --yes를 붙인다.
"""

import argparse
import json
import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from run import evaluate
from vectors import CACHE, by_meaning, load_vectors, meaning, save_vectors

from app.cli import load_label
from app.core.matching import AUTO_THRESHOLD, similarity
from app.core.schema import DocumentType
from app.core.specs import ParsedItem, SpecRelation, compare_specs, parse_item
from app.llm.base import LlmError
from app.llm.embeddings import (
    EMBEDDING_MODEL,
    EMBEDDING_PRICE,
    GeminiEmbedder,
    Vector,
)

ROOT = Path(__file__).resolve().parents[1]
DEV = ROOT / "samples" / "dev"
ASSUMED_TOKENS_PER_NAME = 40


@dataclass(frozen=True)
class NamePair:
    """규격이 어긋나지 않는 발주 품목과 명세 품목."""

    folder: str
    left: str
    right: str
    same_item: bool
    can_link: bool
    """규격까지 같아 유사도만 높으면 자동으로 이어질 수 있는 쌍."""
    characters: float
    meaning: float


def dev_items() -> dict[str, tuple[list[ParsedItem], list[ParsedItem]]]:
    items = {}
    for path in sorted(DEV.glob("*/labels.json")):
        sides = []
        for kind in (DocumentType.PURCHASE_ORDER, DocumentType.DELIVERY_STATEMENT):
            label = load_label(path.with_name(f"{kind}.pdf"))
            assert label
            sides.append([parse_item(line.raw.item_name, line.raw.spec) for line in label.lines])
        items[path.parent.name] = (sides[0], sides[1])
    return items


def missing_names(vectors: dict[str, Vector]) -> list[str]:
    """임베딩을 받지 않은 품목명. 규격을 뺀 이름만 보낸다."""
    names = {item.name for sides in dev_items().values() for side in sides for item in side}
    return sorted(names - vectors.keys())


def name_pairs(vectors: dict[str, Vector]) -> list[NamePair]:
    """같은 세트 안에서 만들 수 있는 모든 쌍. 규격이 다른 쌍은 규칙이 이미 막으므로 뺀다."""
    score = meaning(vectors)
    pairs = []
    for folder, (order, statement) in dev_items().items():
        labels = json.loads((DEV / folder / "labels.json").read_text(encoding="utf-8"))
        same = {(match["order_line"], match["statement_line"]) for match in labels["matches"]}
        for i, a in enumerate(order, start=1):
            for j, b in enumerate(statement, start=1):
                relation = compare_specs(a, b)
                if relation is SpecRelation.CONFLICT:
                    continue
                pairs.append(
                    NamePair(
                        folder,
                        a.name,
                        b.name,
                        (i, j) in same,
                        relation is SpecRelation.SAME,
                        similarity(a, b),
                        score(a, b),
                    )
                )
    return pairs


def show(pairs: Sequence[NamePair]) -> None:
    for title, name in (("글자 겹침", "characters"), ("임베딩", "meaning")):
        same = sorted(getattr(p, name) for p in pairs if p.same_item)
        other = sorted(getattr(p, name) for p in pairs if not p.same_item)
        print(
            f"{title}: 같은 품목 {len(same)}쌍 {same[0]:.3f}~{same[-1]:.3f}, "
            f"다른 품목 {len(other)}쌍 {other[0]:.3f}~{other[-1]:.3f}"
        )
    left = [p for p in pairs if p.same_item and p.characters < AUTO_THRESHOLD]
    near = sorted((p for p in pairs if not p.same_item), key=lambda p: -p.meaning)[:12]
    for title, chosen in (
        ("규칙으로 잇지 못한 같은 품목", left),
        ("임베딩 점수가 높은 다른 품목", near),
    ):
        print(f"\n{title}")
        for p in chosen:
            scores = f"글자 {p.characters:.3f}, 임베딩 {p.meaning:.3f}"
            print(f"  {p.folder} {p.left} ↔ {p.right}: {scores}")


def compare_thresholds(vectors: dict[str, Vector], pairs: Sequence[NamePair]) -> None:
    """기준값마다 개발용 10세트를 채점한다. 품목은 정답 데이터를 쓴다."""
    folders = [DEV / name for name in dev_items()]
    risky = [p for p in pairs if not p.same_item and p.can_link]
    print("\n방식          맞게 연결  후보  놓침  잘못 연결  오류 검출  품목 경고  위험한 쌍")
    for auto in (None, 0.92, 0.94, 0.95, 0.96, 0.97, 0.98, 0.99):
        fallback = by_meaning(vectors, auto) if auto else None
        score = evaluate(folders, None, fallback).comparison
        name = f"임베딩 {auto:.2f}" if auto else "규칙만     "
        near = sum(p.meaning >= auto for p in risky) if auto else 0
        print(
            f"{name}   {score.linked}/{score.pairs}      {score.candidates}     {score.missed}"
            f"     {score.wrong_links}          {score.found.good}/{score.found.total}"
            f"        {score.item_alarms.good}/{score.item_alarms.total}       {near}"
        )
    print("위험한 쌍: 규격은 같고 점수가 기준을 넘는 다른 품목. 둘 다 상대가 없으면 이어진다")


def main() -> int:
    parser = argparse.ArgumentParser(description="규칙과 임베딩 비교 (개발용)")
    parser.add_argument("--yes", action="store_true", help="비용을 확인했으니 실제로 호출한다")
    args = parser.parse_args()

    vectors = load_vectors()
    names = missing_names(vectors)
    if names:
        cost = EMBEDDING_PRICE.cost(ASSUMED_TOKENS_PER_NAME * len(names), 0)
        print(
            f"{EMBEDDING_MODEL}, 품목명 {len(names)}개, 예상 비용 약 ${cost:.5f} (토큰 수는 가정)"
        )
        if not args.yes:
            print("호출하지 않았습니다. 실제로 호출하려면 --yes를 붙이세요.")
            return 0
        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            print("GEMINI_API_KEY가 없습니다. .env에 넣어 주세요.", file=sys.stderr)
            return 1
        try:
            vectors |= dict(zip(names, GeminiEmbedder(api_key).embed(names), strict=True))
        except LlmError as error:
            print(f"임베딩을 받지 못했습니다: {error}", file=sys.stderr)
            return 1
        save_vectors(CACHE, vectors)
    pairs = name_pairs(vectors)
    show(pairs)
    compare_thresholds(vectors, pairs)
    return 0


if __name__ == "__main__":
    sys.exit(main())
