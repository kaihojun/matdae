"""샘플 세트를 채점해 지표 표를 보여준다.

저장소 폴더에서 실행한다: uv run --project backend python evaluate/run.py dev --labels
--labels   AI 응답 대신 정답 데이터로 대조 규칙만 채점한다
--call     저장된 응답이 없는 문서를 AI로 읽는다. --yes가 없으면 예상 비용만 보여준다
--limit N  --call로 이번에 읽을 문서 수. 다 읽지 않았으면 읽은 문서의 추출 점수만 보여준다
--rules-only  임베딩 없이 규칙으로만 연결한다. 없으면 규칙으로 잇지 못한 품목에 임베딩을 쓴다
--final    평가용(test)을 채점하려면 반드시 붙인다. 모델과 규칙을 확정한 뒤에만 쓴다
"""

import argparse
import io
import json
import os
import statistics
import sys
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from metrics import ComparisonScore, ExtractionScore, Found, score_comparison, score_extraction
from vectors import CACHE, by_meaning, load_vectors, save_vectors

from app.cli import (
    DEFAULT_MODEL,
    PRICES,
    create_client,
    key_name,
    load_label,
    pad_text,
    saved_answer,
    text_width,
)
from app.core.matching import MEANING_AUTO_THRESHOLD, RULES_VERSION, Fallback, match_lines
from app.core.reconcile import reconcile
from app.core.schema import DocumentType, ExtractedDocument, RawDocument, to_extracted
from app.core.specs import parse_item
from app.llm.base import (
    MAX_ATTEMPTS,
    MAX_OUTPUT_TOKENS,
    ExtractionError,
    LlmClient,
    LlmError,
    extract,
)
from app.llm.embeddings import EMBEDDING_MODEL, GeminiEmbedder, Vector
from app.llm.prompts import PROMPT_VERSION

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples"
RESPONSES = ROOT / "evaluate" / "responses"
RESULTS = ROOT / "evaluate" / "results"
SPLIT_NAMES = {"dev": "개발용", "test": "첫 평가용(개발용으로 전환)", "test2": "평가용"}
KIND_NAMES = {
    "qty_diff": "수량 차이",
    "price_diff": "단가 차이",
    "missing": "품목 누락",
    "extra": "발주하지 않은 품목",
    "amount_error": "계산 오류",
    "unit_check": "단위 차이",
    "substitute": "대체품",
}
# 1단계에서 기록한 토큰 수에 늘어난 품목 수를 반영한 어림값 (입력, 출력)
ASSUMED_TOKENS = {"claude-haiku-5-5": (5000, 600), "gemini-3.8-flash": (850, 1100)}
WORST_INPUT_TOKENS = 10_000


@dataclass(frozen=True)
class Task:
    pdf: Path
    response: Path
    """AI 응답을 저장하는 파일."""


def tasks(folder: Path, responses: Path) -> list[Task]:
    return [
        Task(folder / f"{kind}.pdf", responses / f"{folder.name}_{kind}.json")
        for kind in (DocumentType.PURCHASE_ORDER, DocumentType.DELIVERY_STATEMENT)
    ]


def _read_json(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, ensure_ascii=False, indent=2, default=str)
    path.write_text(text + "\n", encoding="utf-8", newline="\n")


# AI 호출


def _attempt_cost(model: str, attempts: Sequence[dict[str, Any]]) -> Decimal:
    tokens = [(a["input_tokens"], a["output_tokens"]) for a in attempts]
    return sum((PRICES[model].cost(*pair) for pair in tokens), Decimal(0))


def spent(root: Path) -> Decimal:
    """지금까지 저장된 모든 응답의 비용. 유료 요금으로 계산한다."""
    records = [_read_json(path) for path in root.rglob("*.json")]
    return sum((_attempt_cost(r["model"], r["attempts"]) for r in records), Decimal(0))


def call_missing(
    todo: Sequence[Task], client: LlmClient, budget: Decimal, responses_root: Path
) -> bool:
    """문서를 하나씩 읽어 저장한다. 다음 문서가 상한을 넘길 수 있으면 멈추고 False."""
    used = spent(responses_root)
    price = PRICES[client.model]
    worst = price.cost(WORST_INPUT_TOKENS, MAX_OUTPUT_TOKENS) * MAX_ATTEMPTS
    for number, task in enumerate(todo, start=1):
        if used + worst > budget:
            print(f"비용 상한 ${budget}을 넘길 수 있어 멈췄습니다. 지금까지 ${used:.4f}")
            return False
        # 실패한 문서를 다시 부를 때도 앞선 시도의 비용과 실패 기록을 남긴다
        before = _read_json(task.response)["attempts"] if task.response.exists() else []
        error: str | None = None
        response: dict[str, Any] | None = None
        try:
            result = extract(client, task.pdf.read_bytes())
            attempts, response = result.attempts, result.response.raw
        except ExtractionError as failure:
            attempts, error = failure.attempts, str(failure)
        new = [
            {
                "date": date.today().isoformat(),
                "seconds": round(attempt.seconds, 2),
                "input_tokens": attempt.response.usage.input_tokens if attempt.response else 0,
                "output_tokens": attempt.response.usage.output_tokens if attempt.response else 0,
                "error": attempt.error,
                "failed_response": (
                    attempt.response.raw if attempt.error and attempt.response else None
                ),
            }
            for attempt in attempts
        ]
        record = {
            "model": client.model,
            "prompt_version": PROMPT_VERSION,
            "error": error,
            "attempts": before + new,
            "response": response,
        }
        _write_json(task.response, record)
        used += _attempt_cost(client.model, new)
        state = f"실패: {error}" if error else "읽음"
        print(f"[{number}/{len(todo)}] {task.response.stem} {state} (합계 ${used:.4f})")
    return True


def _run_calls(
    args: argparse.Namespace,
    folders: Sequence[Path],
    responses: Path,
    make_client: Callable[[str, str], LlmClient],
) -> bool:
    todo = [
        task
        for folder in folders
        for task in tasks(folder, responses)
        if not task.response.exists() or _read_json(task.response)["response"] is None
    ][: args.limit]
    price = PRICES[args.model]
    each = price.cost(*ASSUMED_TOKENS[args.model])
    print(f"모델 {args.model}, 프롬프트 {PROMPT_VERSION}, 읽을 문서 {len(todo)}개")
    print(f"예상 비용 약 ${each * len(todo):.3f} (유료 요금, 토큰 수는 가정)")
    print(f"지금까지 쓴 비용 ${spent(args.responses):.4f}, 상한 ${args.budget}")
    if not args.yes:
        print("호출하지 않았습니다. 실제로 호출하려면 --yes를 붙이세요.")
        return False
    if args.prompt != PROMPT_VERSION:
        raise ValueError(f"지금 프롬프트는 {PROMPT_VERSION}라 {args.prompt}로 부를 수 없습니다")
    if not todo:
        return True
    api_key = os.environ.get(key_name(args.model))
    if not api_key:
        raise ValueError(f"{key_name(args.model)}가 없습니다. .env에 넣어 주세요.")
    return call_missing(todo, make_client(api_key, args.model), args.budget, args.responses)


# 채점


@dataclass
class Report:
    extraction: ExtractionScore | None
    """정답 데이터를 그대로 썼으면 None."""
    comparison: ComparisonScore
    seconds: list[float]
    cost: Decimal


def format_partial(folders: Sequence[Path], responses: Path) -> str:
    """일부 문서만 읽었을 때의 추출 점수. 세트가 다 차지 않아 대조는 채점하지 않는다."""
    score = ExtractionScore()
    output = []
    for task in (task for folder in folders for task in tasks(folder, responses)):
        label = load_label(task.pdf)
        if label is None or not task.response.exists():
            continue
        record = _read_json(task.response)
        actual = None
        if record["response"] is not None:
            actual = to_extracted(RawDocument.model_validate_json(saved_answer(task.response)))
        score_extraction(score, task.response.stem, actual, label)
        attempts = record["attempts"]
        errors = [attempt["error"] for attempt in attempts if attempt["error"]]
        output.append(
            f"{task.response.stem}: {'읽음' if actual else '실패'}, 호출 {len(attempts)}번, "
            f"{sum(attempt['seconds'] for attempt in attempts):.1f}초, "
            f"${_attempt_cost(record['model'], attempts):.4f}"
            + (f", 오류: {' / '.join(errors)}" if errors else "")
        )
    output += ["", *(f"추출: {name} {count}" for name, count in score.fields.items())]
    output += [f"- {note}" for note in score.notes]
    return "\n".join(output)


def _item(document: ExtractedDocument, number: int | None) -> str:
    if number is None:
        return "-"
    raw = document.lines[number - 1].raw
    return " ".join(text for text in (raw.item_name, raw.spec) if text) or "(이름 없음)"


@dataclass(frozen=True)
class Reading:
    """문서 1장의 정답과 AI가 읽은 값."""

    task: Task
    label: ExtractedDocument
    record: dict[str, Any] | None
    """저장된 AI 응답. 정답 데이터를 쓰면 None."""
    actual: ExtractedDocument | None
    """대조에 쓸 값. 읽지 못했으면 None."""


def read_set(folder: Path, responses: Path | None) -> tuple[Reading, Reading]:
    """발주서와 거래명세서. responses가 없으면 정답 데이터를 AI가 읽은 값처럼 쓴다."""
    readings = []
    for task in tasks(folder, responses or folder):
        label = load_label(task.pdf)
        if label is None:
            raise ValueError(f"정답이 없습니다: {task.pdf}")
        if responses is None:
            readings.append(Reading(task, label, None, label))
            continue
        record = _read_json(task.response)
        actual = None
        if record["response"] is not None:
            actual = to_extracted(RawDocument.model_validate_json(saved_answer(task.response)))
        readings.append(Reading(task, label, record, actual))
    return readings[0], readings[1]


def unlinked_names(folders: Sequence[Path], responses: Path | None) -> set[str]:
    """규칙으로 잇지 못해 임베딩이 필요한 품목명. 한쪽에만 남았으면 견줄 상대가 없어 뺀다."""
    names: set[str] = set()
    for folder in folders:
        order, statement = (reading.actual for reading in read_set(folder, responses))
        if order is None or statement is None:
            continue
        links = match_lines(order.lines, statement.lines).links
        linked = {pair.order_line for pair in links}, {pair.statement_line for pair in links}
        left = [
            [
                parse_item(line.raw.item_name, line.raw.spec).name
                for number, line in enumerate(document.lines, start=1)
                if number not in done
            ]
            for document, done in zip((order, statement), linked, strict=True)
        ]
        if all(left):
            names.update(*left)
    return names


def evaluate(
    folders: Sequence[Path], responses: Path | None, fallback: Fallback | None = None
) -> Report:
    """responses가 없으면 정답 데이터를 AI가 읽은 값처럼 쓴다."""
    report = Report(ExtractionScore() if responses else None, ComparisonScore(), [], Decimal(0))
    for folder in folders:
        labels = _read_json(folder / "labels.json")
        readings = read_set(folder, responses)
        answers = [reading.label for reading in readings]
        for reading in readings:
            if report.extraction is None or reading.record is None:
                continue
            attempts = reading.record["attempts"]
            if reading.actual:
                report.seconds.append(sum(attempt["seconds"] for attempt in attempts))
            report.cost += _attempt_cost(reading.record["model"], attempts)
            score_extraction(
                report.extraction, reading.task.response.stem, reading.actual, reading.label
            )

        order, statement = (reading.actual for reading in readings)
        result = None
        if order and statement:
            try:
                result = reconcile(order, statement, fallback)
            except ValueError as error:
                # 문서 종류를 거꾸로 읽은 경우
                report.comparison.notes.append(f"{folder.name}: {error}")

        def describe(
            left: int | None, right: int | None, answers: list[ExtractedDocument] = answers
        ) -> str:
            return f"{_item_or_number(answers[0], left)} ↔ {_item_or_number(answers[1], right)}"

        score_comparison(report.comparison, folder.name, result, labels, describe)
    return report


def _item_or_number(document: ExtractedDocument, number: int | None) -> str:
    """AI가 정답보다 많은 행을 읽었으면 정답에 없는 번호일 수 있다."""
    if number is not None and number > len(document.lines):
        return f"(정답에 없는 {number}행)"
    return _item(document, number)


def format_report(title: str, report: Report) -> str:
    score = report.comparison
    rows: list[tuple[str, str]] = []
    if report.extraction is None:
        rows.append(("추출 정확도", "측정하지 않음 (정답 데이터를 그대로 씀)"))
    else:
        rows += [(f"추출: {name}", str(count)) for name, count in report.extraction.fields.items()]
        rows.append(("추출: 모든 값이 맞은 문서", str(report.extraction.documents)))
        rows.append(("추출: 읽지 못한 문서", f"{report.extraction.failed}개"))
    share = f" ({score.linked / score.pairs:.1%})" if score.pairs else ""
    rows += [
        ("연결: 맞게 연결", f"{score.pairs}쌍 중 {score.linked}쌍{share}"),
        ("연결: 후보로 남김", f"{score.candidates}쌍"),
        ("연결: 놓침", f"{score.missed}쌍"),
        ("연결: 다른 품목과 잘못 연결", f"{score.wrong_links}쌍"),
        ("오류 검출", str(score.found).replace("개", "건")),
    ]
    for kind, name in KIND_NAMES.items():
        if kind in score.errors:
            counts = score.errors[kind]
            detail = ", ".join(f"{state} {counts[state]}건" for state in Found if counts[state])
            rows.append((f"  {name}", detail))
    rows += [
        ("잘못된 경고: 문제없는 품목", str(score.item_alarms)),
        ("잘못된 경고: 정상 세트", str(score.set_alarms)),
        ("잘못된 경고: 문서 전체의 계산", f"{score.document_alarms}건"),
    ]
    if score.failed_sets:
        rows.append(("대조하지 못한 세트", f"{score.failed_sets}개"))
    if report.extraction is not None:
        median = f"{statistics.median(report.seconds):.1f}초" if report.seconds else "해당 없음"
        count = report.extraction.documents.total
        rows.append(("문서당 읽는 시간 (중앙값)", median))
        rows.append(("비용 (유료 요금)", f"${report.cost:.4f}, 문서당 ${report.cost / count:.5f}"))

    width = max(text_width(name) for name, _ in rows)
    output = [title, "", f"{pad_text('지표', width)}  결과"]
    output.append("-" * (width + 2 + max(text_width(value) for _, value in rows)))
    output += [f"{pad_text(name, width)}  {value}" for name, value in rows]
    notes = [*(report.extraction.notes if report.extraction else ()), *score.notes]
    if notes:
        output += ["", "살펴볼 것", *(f"- {note}" for note in notes)]
    return "\n".join(output)


def _vectors(
    path: Path,
    names: set[str],
    may_call: bool,
    embed: Callable[[Sequence[str]], list[Vector]] | None,
) -> dict[str, Vector]:
    """필요한 임베딩을 읽는다. 없는 것은 호출해도 될 때만 받아 저장한다."""
    vectors = load_vectors(path)
    missing = sorted(names - vectors.keys())
    if not missing:
        return vectors
    if not may_call:
        raise ValueError(
            f"임베딩이 없는 품목명이 {len(missing)}개 있습니다. "
            "--call --yes로 받거나 --rules-only를 붙이세요"
        )
    if embed is None:
        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            raise ValueError("GEMINI_API_KEY가 없습니다. .env에 넣어 주세요.")
        embed = GeminiEmbedder(api_key).embed
    print(f"{EMBEDDING_MODEL}에 품목명 {len(missing)}개를 보냅니다")
    vectors |= dict(zip(missing, embed(missing), strict=True))
    save_vectors(path, vectors)
    return vectors


def main(
    argv: Sequence[str] | None = None,
    make_client: Callable[[str, str], LlmClient] = create_client,
    embed: Callable[[Sequence[str]], list[Vector]] | None = None,
) -> int:
    parser = argparse.ArgumentParser(description="샘플 세트를 채점한다")
    parser.add_argument("split", choices=tuple(SPLIT_NAMES))
    parser.add_argument("--labels", action="store_true", help="정답 데이터로 대조 규칙만 채점")
    parser.add_argument("--model", default=DEFAULT_MODEL, choices=sorted(PRICES))
    parser.add_argument("--prompt", default=PROMPT_VERSION, help="채점할 응답의 프롬프트 버전")
    parser.add_argument("--call", action="store_true", help="저장된 응답이 없는 문서를 AI로 읽는다")
    parser.add_argument("--yes", action="store_true", help="비용을 확인했으니 실제로 호출한다")
    parser.add_argument("--limit", type=int, help="이번에 읽을 문서 수")
    parser.add_argument("--budget", type=Decimal, default=Decimal(1), help="누적 비용 상한(달러)")
    parser.add_argument("--final", action="store_true", help="평가용을 채점한다")
    parser.add_argument("--rules-only", action="store_true", help="임베딩 없이 규칙으로만 연결")
    parser.add_argument("--embeddings", type=Path, default=CACHE)
    parser.add_argument("--save", action="store_true", help="결과를 evaluate/results/에 저장")
    parser.add_argument("--samples", type=Path, default=SAMPLES)
    parser.add_argument("--responses", type=Path, default=RESPONSES)
    parser.add_argument("--results", type=Path, default=RESULTS)
    args = parser.parse_args(argv)

    if args.split == "test2" and not args.final:
        print(
            "평가용은 모델과 규칙을 확정한 뒤에만 채점합니다. 확정했다면 --final을 붙이세요.",
            file=sys.stderr,
        )
        return 1
    if args.limit is not None and args.limit < 1:
        print("--limit은 1 이상이어야 합니다", file=sys.stderr)
        return 1
    if args.labels and args.call:
        print("--labels와 --call은 함께 쓸 수 없습니다", file=sys.stderr)
        return 1

    folders = sorted(path.parent for path in (args.samples / args.split).glob("*/labels.json"))
    if not folders:
        print(f"세트가 없습니다: {args.samples / args.split}", file=sys.stderr)
        return 1
    responses = None if args.labels else args.responses / args.model / args.prompt
    try:
        if args.call and responses:
            if not _run_calls(args, folders, responses, make_client):
                return 0 if not args.yes else 1
            print()
        if responses:
            missing = [t for f in folders for t in tasks(f, responses) if not t.response.exists()]
            if missing and args.call and args.limit:
                print(format_partial(folders, responses))
                print(f"\n아직 읽지 않은 문서 {len(missing)}개")
                return 0
            if missing:
                raise ValueError(f"저장된 응답이 없는 문서가 {len(missing)}개 있습니다")
        fallback = None
        if not args.rules_only:
            may_call = args.call and args.yes
            vectors = _vectors(args.embeddings, unlinked_names(folders, responses), may_call, embed)
            fallback = by_meaning(vectors)
        report = evaluate(folders, responses, fallback)
    except (OSError, ValueError, LlmError) as error:
        print(f"채점할 수 없습니다: {error}", file=sys.stderr)
        return 1

    source = "정답 데이터" if args.labels else f"{args.model}, 프롬프트 {args.prompt}"
    source += f", 연결 규칙 {RULES_VERSION}"
    if not args.rules_only:
        source += f" + 임베딩 {MEANING_AUTO_THRESHOLD}"
    today = date.today().isoformat()
    text = format_report(
        f"{SPLIT_NAMES[args.split]} {len(folders)}세트 ({source}) {today}",
        report,
    )
    print(text)
    if args.save:
        name = f"{today}_{args.split}_" + (
            "labels" if args.labels else f"{args.model}_{args.prompt}"
        )
        name += f"_{RULES_VERSION}" + ("" if args.rules_only else "_embedding")
        _write_json(args.results / f"{name}.json", asdict(report))
        path = args.results / f"{name}.txt"
        path.write_text(text + "\n", encoding="utf-8", newline="\n")
        print(f"\n저장했습니다: {path}")
    return 0


if __name__ == "__main__":
    # 윈도우에서 출력을 파일로 넘길 때 표현할 수 없는 글자 때문에 멈추지 않게 한다
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="backslashreplace")
    sys.exit(main())
