"""실제 AI 응답을 저장해 두고 다시 읽어 정답과 비교한다. AI를 호출하지 않는다."""

import json
from pathlib import Path

import pytest
from conftest import SAMPLES

from app.cli import DEFAULT_MODEL, compare, compare_others, load_label
from app.llm.base import LlmResponse, Usage, parse_response

FIXTURES = Path(__file__).parent / "fixtures"
RECORDED = sorted(FIXTURES.glob("*/*.json"))


def answer(path: Path) -> str:
    """모델마다 다른 응답 모양에서 답 글자만 꺼낸다."""
    raw = json.loads(path.read_text(encoding="utf-8"))["response"]
    if "output_text" in raw:
        return str(raw["output_text"])
    return "".join(block["text"] for block in raw["content"] if block["type"] == "text")


def test_default_model_has_every_sample() -> None:
    names = {path.stem for path in RECORDED if path.parent.name == DEFAULT_MODEL}
    assert names == {f"{pdf.parent.name}_{pdf.stem}" for pdf in SAMPLES.glob("*/*.pdf")}


@pytest.mark.parametrize("path", RECORDED, ids=lambda path: f"{path.parent.name}/{path.stem}")
def test_recorded_response_matches_label(path: Path) -> None:
    document = parse_response(LlmResponse(answer(path), True, Usage(0, 0), {}))
    folder, name = path.stem.split("_", 1)
    label = load_label(SAMPLES / folder / f"{name}.pdf")
    assert label is not None
    assert compare(document, label) == (16, 16, [])
    assert compare_others(document, label)[2] == []
