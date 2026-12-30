import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

SAMPLES = Path(__file__).resolve().parents[2] / "samples" / "check"


@pytest.fixture(autouse=True)
def no_real_api(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """실수로도 실제 AI를 호출하지 않도록 키를 지운다."""
    for name in (
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "ANTHROPIC_BASE_URL",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "EXTRACTION_MODEL",
    ):
        monkeypatch.delenv(name, raising=False)
    yield


@pytest.fixture
def baseline_labels() -> dict[str, Any]:
    text = (SAMPLES / "baseline" / "labels.json").read_text(encoding="utf-8")
    labels: dict[str, Any] = json.loads(text)
    return labels


@pytest.fixture
def raw_order(baseline_labels: dict[str, Any]) -> dict[str, Any]:
    """직접 만든 가짜 AI 답. 실제 모델의 응답이 아니다."""
    order: dict[str, Any] = baseline_labels["documents"]["purchase_order.pdf"]
    return order
