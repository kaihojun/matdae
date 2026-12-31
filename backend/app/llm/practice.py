"""연습 모드. 샘플 PDF에 저장해 둔 Claude의 응답을 돌려준다. AI를 호출하지 않는다.

기준 예시의 응답은 프롬프트 v2로 받은 것이다.
"""

import hashlib
import json
from pathlib import Path

from app.config import ROOT
from app.llm.base import PDF, FatalLlmError, LlmResponse, Usage
from app.llm.claude import DEFAULT_MODEL
from app.llm.prompts import PROMPT_VERSION

RESPONSE_FOLDERS = (
    ROOT / "backend" / "tests" / "fixtures" / DEFAULT_MODEL,
    ROOT / "evaluate" / "responses" / DEFAULT_MODEL / PROMPT_VERSION,
)


def _index() -> dict[str, Path]:
    """샘플 PDF의 내용(해시)으로 저장된 응답을 찾는 표."""
    found: dict[str, Path] = {}
    for pdf in sorted((ROOT / "samples").glob("*/*/*.pdf")):
        for folder in RESPONSE_FOLDERS:
            response = folder / f"{pdf.parent.name}_{pdf.stem}.json"
            if response.exists():
                found[hashlib.sha256(pdf.read_bytes()).hexdigest()] = response
    return found


class PracticeClient:
    model = f"practice:{DEFAULT_MODEL}"
    """실제 호출 기록과 섞이지 않게 표시한다."""

    def __init__(self) -> None:
        self._responses = _index()

    def generate(self, data: bytes, media_type: str = PDF) -> LlmResponse:
        path = self._responses.get(hashlib.sha256(data).hexdigest())
        if path is None:
            raise FatalLlmError("연습 모드에서는 저장된 응답이 있는 샘플 PDF만 읽을 수 있습니다")
        raw = json.loads(path.read_text(encoding="utf-8"))["response"]
        return LlmResponse(
            text="".join(block["text"] for block in raw["content"] if block["type"] == "text"),
            complete=raw["stop_reason"] == "end_turn",
            usage=Usage(raw["usage"]["input_tokens"], raw["usage"]["output_tokens"]),
            raw=raw,
        )
