import json
from pathlib import Path
from typing import Any

import pytest
from builders import ORDER as PO
from builders import STATEMENT, document, row
from conftest import SAMPLES

from app.cli import DEFAULT_MODEL, create_client, format_comparison, main
from app.core.reconcile import reconcile
from app.llm.base import PDF, LlmClient, LlmResponse, Usage
from app.llm.claude import ClaudeClient
from app.llm.gemini import GeminiClient

ORDER = SAMPLES / "baseline" / "purchase_order.pdf"


def forbidden(api_key: str, model: str) -> LlmClient:
    raise AssertionError("AI를 호출하면 안 된다")


class FakeClient:
    model = "fake"

    def __init__(self, answer: dict[str, Any]) -> None:
        self.answer = answer

    def generate(self, data: bytes, media_type: str = PDF) -> LlmResponse:
        return LlmResponse(json.dumps(self.answer), True, Usage(1000, 2000), {"id": "fake"})


def test_shows_cost_and_does_not_call(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-key")
    assert main(["extract", str(ORDER)], forbidden) == 0
    output = capsys.readouterr().out
    assert "약 $0.003, 최대 약 $0.014" in output
    assert "호출하지 않았습니다" in output


def test_missing_key(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["extract", str(ORDER), "--yes"], forbidden) == 1
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err


def test_not_a_pdf(tmp_path: Path) -> None:
    path = tmp_path / "fake.pdf"
    path.write_text("PDF 아님", encoding="utf-8")
    assert main(["extract", str(path), "--yes"], forbidden) == 1


def test_matching_answer_passes_and_is_saved(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
    raw_order: dict[str, Any],
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-key")
    args = ["extract", str(ORDER), "--yes", "--save", str(tmp_path)]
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
    assert main(["extract", str(ORDER), "--yes"], lambda key, model: FakeClient(raw_order)) == 1
    output = capsys.readouterr().out
    assert "20개 중 15개 일치" in output
    assert "1행 quantity: 정답 100, 읽은 값 999" in output


def test_model_decides_client_and_key(capsys: pytest.CaptureFixture[str]) -> None:
    assert isinstance(create_client("fake", "claude-haiku-5-5"), ClaudeClient)
    assert isinstance(create_client("fake", "gemini-3.8-flash"), GeminiClient)
    assert main(["extract", str(ORDER), "--yes", "--model", "gemini-3.8-flash"], forbidden) == 1
    assert "GEMINI_API_KEY" in capsys.readouterr().err
    assert main(["extract", str(ORDER), "--model", "unknown"], forbidden) == 1


@pytest.mark.parametrize("option", [[], ["--labels"]])
def test_compare_shows_table(option: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["compare", *option], forbidden) == 0
    output = capsys.readouterr().out
    assert [line.split("  ")[-1].strip() for line in output.splitlines()[4:8]] == [
        "수량 다름 (100 → 90)",
        "일치",
        "단가 다름 (30 → 35)",
        "일치",
    ]
    assert "합계 59,400" in output and "합계 58,850" in output
    assert "확인할 항목이 2개 있습니다." in output


def test_compare_says_where_values_came_from(capsys: pytest.CaptureFixture[str]) -> None:
    main(["compare"], forbidden)
    assert f"저장된 {DEFAULT_MODEL} 응답" in capsys.readouterr().out
    main(["compare", "--labels"], forbidden)
    assert "정답 데이터" in capsys.readouterr().out


def test_compare_without_saved_response(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["compare", "--responses", str(tmp_path)], forbidden) == 1
    assert "저장된 응답이 없습니다" in capsys.readouterr().err


def test_compare_text_for_every_other_result() -> None:
    order = document(
        PO,
        row("볼트 M8×30"),
        row("장갑", unit="박스"),
        row("너트 M8"),
        row("테이프", amount="1"),
        row("앵커 M6×50"),
    )
    statement = document(
        STATEMENT,
        row("볼트 M8×35"),
        row("장갑", unit="EA"),
        row("너트 M8", None),
        row("테이프"),
        row("앵커 M6"),
        total_amount="1",
    )
    text = format_comparison(reconcile(order, statement), order, statement)
    for expected in (
        "명세서에 없음",
        "발주하지 않은 품목",
        "단위가 달라 확인 필요 (박스 / EA)",
        "수량을 읽지 못함",
        "계산이 맞지 않음, 원본 확인",
        "같은 품목인지 확인",
        "계산이 맞지 않음: 4행 수량×단가 = 1,000, 문서에는 1",
        "값이 없어 확인하지 못함: 3행 수량×단가",
        "문서에는 1",
    ):
        assert expected in text


def test_compare_all_match() -> None:
    order, statement = document(PO, row("볼트")), document(STATEMENT, row("볼트"))
    text = format_comparison(reconcile(order, statement), order, statement)
    assert text.endswith("모두 일치합니다.")


def test_compare_shows_spec_column() -> None:
    """이름이 같고 규격만 다른 품목을 표에서 구분할 수 있다."""
    order = document(PO, row("쓰레기봉투", spec="50L"), row("쓰레기봉투", spec="100L"))
    statement = document(STATEMENT, row("쓰레기봉투 100L"), row("쓰레기봉투", spec="50L"))
    lines = format_comparison(reconcile(order, statement), order, statement).splitlines()
    assert [line.split() for line in lines[2:4]] == [
        ["쓰레기봉투", "50L", "쓰레기봉투", "50L", "일치"],
        ["쓰레기봉투", "100L", "쓰레기봉투", "100L", "일치"],
    ]
