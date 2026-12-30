import json
from pathlib import Path
from typing import Any

import pytest
from conftest import SAMPLES

from app.cli import DEFAULT_MODEL, create_client, main
from app.llm.base import LlmClient, LlmResponse, Usage
from app.llm.claude import ClaudeClient
from app.llm.gemini import GeminiClient

ORDER = SAMPLES / "baseline" / "purchase_order.pdf"


def forbidden(api_key: str, model: str) -> LlmClient:
    raise AssertionError("AI를 호출하면 안 된다")


class FakeClient:
    model = "fake"

    def __init__(self, answer: dict[str, Any]) -> None:
        self.answer = answer

    def generate(self, pdf: bytes) -> LlmResponse:
        return LlmResponse(json.dumps(self.answer), True, Usage(1000, 2000), {"id": "fake"})


def test_shows_cost_and_does_not_call(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-key")
    assert main([str(ORDER)], forbidden) == 0
    output = capsys.readouterr().out
    assert "약 $0.003, 최대 약 $0.014" in output
    assert "호출하지 않았습니다" in output


def test_missing_key(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([str(ORDER), "--yes"], forbidden) == 1
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err


def test_not_a_pdf(tmp_path: Path) -> None:
    path = tmp_path / "fake.pdf"
    path.write_text("PDF 아님", encoding="utf-8")
    assert main([str(path), "--yes"], forbidden) == 1


def test_matching_answer_passes_and_is_saved(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    raw_order: dict[str, Any],
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-key")
    args = [str(ORDER), "--yes", "--save", str(tmp_path)]
    assert main(args, lambda key, model: FakeClient(raw_order)) == 0
    assert "수량·단위·단가·금액: 16개 중 16개 일치" in capsys.readouterr().out
    saved = (tmp_path / DEFAULT_MODEL / "baseline_purchase_order.json").read_text(encoding="utf-8")
    assert json.loads(saved)["response"] == {"id": "fake"}
    assert "fake-key" not in saved


def test_wrong_and_extra_rows_fail(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], raw_order: dict[str, Any]
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-key")
    raw_order["lines"][0]["quantity"] = "999"
    raw_order["lines"].append(raw_order["lines"][1])
    assert main([str(ORDER), "--yes"], lambda key, model: FakeClient(raw_order)) == 1
    output = capsys.readouterr().out
    assert "20개 중 15개 일치" in output
    assert "1행 quantity: 정답 100, 읽은 값 999" in output


def test_model_decides_client_and_key(capsys: pytest.CaptureFixture[str]) -> None:
    assert isinstance(create_client("fake", "claude-haiku-5-5"), ClaudeClient)
    assert isinstance(create_client("fake", "gemini-3.8-flash"), GeminiClient)
    assert main([str(ORDER), "--yes", "--model", "gemini-3.8-flash"], forbidden) == 1
    assert "GEMINI_API_KEY" in capsys.readouterr().err
    assert main([str(ORDER), "--model", "unknown"], forbidden) == 1
