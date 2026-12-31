"""평가 프로그램 실행. 가짜 응답만 쓰고 AI를 호출하지 않는다."""

import json
import shutil
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import run
from conftest import SAMPLES

from app.cli import DEFAULT_MODEL
from app.llm.base import PDF, FatalLlmError, LlmClient, LlmResponse, Usage
from app.llm.prompts import PROMPT_VERSION

DEV = SAMPLES.parent / "dev"


def forbidden(api_key: str, model: str) -> LlmClient:
    raise AssertionError("AI를 호출하면 안 된다")


class FakeClient:
    """정해 둔 답을 차례로 돌려준다. None이면 실패한다."""

    model = DEFAULT_MODEL

    def __init__(self, answers: Sequence[dict[str, Any] | None]) -> None:
        self.answers = list(answers)

    def generate(self, data: bytes, media_type: str = PDF) -> LlmResponse:
        answer = self.answers.pop(0)
        if answer is None:
            raise FatalLlmError("가짜 오류")
        text = json.dumps(answer)
        raw = {"content": [{"type": "text", "text": text}]}
        return LlmResponse(text, True, Usage(5000, 1000), raw)


@pytest.fixture
def folders(tmp_path: Path) -> list[str]:
    """세트 1개만 있는 샘플 폴더와 빈 응답 폴더."""
    shutil.copytree(DEV / "dev-04", tmp_path / "samples" / "dev" / "dev-04")
    names = ("samples", "responses", "results", "embeddings")
    paths = {name: str(tmp_path / name) for name in names}
    return [text for name, path in paths.items() for text in (f"--{name}", path)]


@pytest.fixture
def answers() -> list[dict[str, Any]]:
    documents = json.loads((DEV / "dev-04" / "labels.json").read_text(encoding="utf-8"))
    return [
        documents["documents"][f"{name}.pdf"] for name in ("purchase_order", "delivery_statement")
    ]


def saved(tmp_path: Path) -> list[dict[str, Any]]:
    folder = tmp_path / "responses" / DEFAULT_MODEL / PROMPT_VERSION
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(folder.glob("*.json"))]


def test_labels_need_no_ai(capsys: pytest.CaptureFixture[str]) -> None:
    assert run.main(["dev", "--labels"], forbidden) == 0
    output = capsys.readouterr().out
    assert "개발용 10세트 (정답 데이터, 연결 규칙" in output
    assert "측정하지 않음" in output
    assert "7건 중" in output


def test_test_split_needs_final(capsys: pytest.CaptureFixture[str]) -> None:
    for option in ("--labels", "--call"):
        assert run.main(["test2", option], forbidden) == 1
        assert "--final" in capsys.readouterr().err


def test_call_shows_cost_first(
    folders: list[str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-key")
    assert run.main(["dev", "--call", *folders], forbidden) == 0
    output = capsys.readouterr().out
    assert "읽을 문서 2개" in output and "호출하지 않았습니다" in output


def test_call_saves_scores_and_does_not_call_again(
    folders: list[str],
    answers: list[dict[str, Any]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-key")
    command = ["dev", "--call", "--yes", "--save", *folders]
    assert run.main(command, lambda key, model: FakeClient(answers)) == 0
    output = capsys.readouterr().out
    assert "2개 중 2개 (100.0%)" in output
    assert "1건 중 1건 (100.0%)" in output
    assert "$0.0020, 문서당 $0.00100" in output
    assert "fake-key" not in json.dumps(saved(tmp_path))
    assert len(list((tmp_path / "results").iterdir())) == 2
    # 저장된 응답이 있으면 다시 부르지 않는다
    assert run.main(command, forbidden) == 0


def test_failure_is_kept_and_retried(
    folders: list[str],
    answers: list[dict[str, Any]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-key")
    command = ["dev", "--call", "--yes", *folders]
    assert run.main(command, lambda key, model: FakeClient([None, answers[1]])) == 0
    output = capsys.readouterr().out
    assert "추출: 읽지 못한 문서" in output and "대조하지 못한 세트" in output
    assert run.main(command, lambda key, model: FakeClient([answers[0]])) == 0
    order = saved(tmp_path)[1]
    assert [attempt["error"] for attempt in order["attempts"]] == ["가짜 오류", None]
    assert order["error"] is None


def test_stops_before_budget(
    folders: list[str],
    answers: list[dict[str, Any]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-key")
    # 한 문서의 최대 비용은 $0.015288이다. 첫 문서만 읽을 수 있는 상한을 준다
    command = ["dev", "--call", "--yes", "--budget", "0.0155", *folders]
    assert run.main(command, lambda key, model: FakeClient(answers)) == 1
    assert "멈췄습니다" in capsys.readouterr().out
    assert len(saved(tmp_path)) == 1
    assert run.spent(tmp_path / "responses") == Decimal("0.001")


def test_missing_responses(folders: list[str], capsys: pytest.CaptureFixture[str]) -> None:
    assert run.main(["dev", *folders], forbidden) == 1
    assert "저장된 응답이 없는 문서가 2개" in capsys.readouterr().err


def test_only_unlinked_names_are_embedded(
    folders: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: Any
) -> None:
    """dev-02에서 규칙으로 잇지 못한 PP밴드 한 쌍만 보낸다."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-key")
    dev = tmp_path / "samples" / "dev"
    shutil.rmtree(dev / "dev-04")
    shutil.copytree(DEV / "dev-02", dev / "dev-02")
    documents = json.loads((DEV / "dev-02" / "labels.json").read_text(encoding="utf-8"))
    answers = [documents["documents"][f"{n}.pdf"] for n in ("purchase_order", "delivery_statement")]
    sent: list[str] = []

    def embed(names: Sequence[str]) -> list[list[float]]:
        sent.extend(names)
        return [[1.0, 0.0] for _ in names]

    # 호출을 허락하지 않으면 멈추고, 규칙만으로는 채점할 수 있다
    assert run.main(["dev", "--labels", *folders], forbidden, embed) == 1
    assert "임베딩이 없는 품목명이 2개" in capsys.readouterr().err
    assert run.main(["dev", "--labels", "--rules-only", *folders], forbidden, embed) == 0
    assert "8쌍 중 7쌍" in capsys.readouterr().out and sent == []

    command = ["dev", "--call", "--yes", *folders]
    assert run.main(command, lambda key, model: FakeClient(answers), embed) == 0
    assert sent == ["pp밴드", "피피밴드"]
    assert "8쌍 중 8쌍" in capsys.readouterr().out
    # 저장된 임베딩이 있으면 다시 보내지 않는다
    assert run.main(command, forbidden, embed) == 0 and len(sent) == 2


def test_limit_reads_only_some_documents(
    folders: list[str],
    answers: list[dict[str, Any]],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-key")
    command = ["dev", "--call", "--yes", "--limit", "1", *folders]
    assert run.main(command, lambda key, model: FakeClient(answers)) == 0
    output = capsys.readouterr().out
    assert "읽을 문서 1개" in output and "아직 읽지 않은 문서 1개" in output
    assert "dev-04_purchase_order: 읽음, 호출 1번" in output
    assert len(saved(tmp_path)) == 1
    # 나머지 한 장을 읽으면 세트가 다 차서 평소처럼 채점한다
    assert run.main(command, lambda key, model: FakeClient(answers[1:])) == 0
    assert "오류 검출" in capsys.readouterr().out


def test_limit_must_be_positive(folders: list[str]) -> None:
    assert run.main(["dev", "--call", "--yes", "--limit", "0", *folders], forbidden) == 1
