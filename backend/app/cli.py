"""추출을 명령줄에서 실행하고 정답과 비교한다.

--yes가 없으면 예상 비용만 보여주고 AI를 호출하지 않는다.
"""

import argparse
import io
import json
import os
import sys
from collections.abc import Callable, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.core.schema import ExtractedDocument, RawDocument, to_extracted
from app.llm import claude, gemini
from app.llm.base import (
    MAX_ATTEMPTS,
    MAX_OUTPUT_TOKENS,
    Attempt,
    ExtractionError,
    LlmClient,
    extract,
)
from app.llm.prompts import PROMPT_VERSION

DEFAULT_MODEL = claude.DEFAULT_MODEL
PRICES = claude.PRICES | gemini.PRICES
MAX_FILE_BYTES = 10 * 1024 * 1024
ASSUMED_INPUT_TOKENS = 5000
ASSUMED_OUTPUT_TOKENS = 5000

REQUIRED_LINE_FIELDS = ("quantity", "unit", "unit_price", "amount")
_LINE_TEXT_FIELDS = ("page", "line_no", "item_name", "spec")
_DOC_TEXT_FIELDS = ("doc_type", "document_no", "order_no", "date", "supplier", "buyer")
_DOC_NUMBER_FIELDS = ("supply_amount", "tax_amount", "total_amount")


def key_name(model: str) -> str:
    """모델에 맞는 API 키의 환경변수 이름."""
    if model.startswith("claude-"):
        return "ANTHROPIC_API_KEY"
    if model.startswith("gemini-"):
        return "GEMINI_API_KEY"
    raise ValueError(f"지원하지 않는 모델입니다: {model}")


def create_client(api_key: str, model: str) -> LlmClient:
    if key_name(model) == "ANTHROPIC_API_KEY":
        return claude.ClaudeClient(api_key, model)
    return gemini.GeminiClient(api_key, model)


def _line_value(document: ExtractedDocument, index: int, field: str) -> Any:
    if index >= len(document.lines):
        return "(행 없음)"
    line = document.lines[index]
    return getattr(line.raw if field == "unit" or field in _LINE_TEXT_FIELDS else line, field)


def compare(actual: ExtractedDocument, expected: ExtractedDocument) -> tuple[int, int, list[str]]:
    """1단계 완료 기준인 품목 행의 네 값을 비교한다. (맞은 수, 전체 수, 다른 값)을 돌려준다."""
    return _compare_lines(actual, expected, REQUIRED_LINE_FIELDS)


def compare_others(
    actual: ExtractedDocument, expected: ExtractedDocument
) -> tuple[int, int, list[str]]:
    """완료 기준 밖의 값(문서 정보, 품목명 등)을 비교한다."""
    correct, total, diffs = _compare_lines(actual, expected, _LINE_TEXT_FIELDS)
    for field in (*_DOC_TEXT_FIELDS, *_DOC_NUMBER_FIELDS):
        is_text = field in _DOC_TEXT_FIELDS
        got = getattr(actual.raw if is_text else actual, field)
        want = getattr(expected.raw if is_text else expected, field)
        total += 1
        if got == want:
            correct += 1
        else:
            diffs.append(f"{field}: 정답 {_show(want)}, 읽은 값 {_show(got)}")
    return correct, total, diffs


def _compare_lines(
    actual: ExtractedDocument, expected: ExtractedDocument, fields: Sequence[str]
) -> tuple[int, int, list[str]]:
    correct, total = 0, 0
    diffs: list[str] = []
    for index in range(max(len(actual.lines), len(expected.lines))):
        for field in fields:
            got, want = _line_value(actual, index, field), _line_value(expected, index, field)
            total += 1
            if got == want:
                correct += 1
            else:
                diffs.append(f"{index + 1}행 {field}: 정답 {_show(want)}, 읽은 값 {_show(got)}")
    return correct, total, diffs


def _show(value: Any) -> str:
    return "null" if value is None else str(value)


def load_label(pdf: Path) -> ExtractedDocument | None:
    """PDF와 같은 폴더의 labels.json에서 정답을 읽는다. 없으면 None."""
    path = pdf.with_name("labels.json")
    if not path.exists():
        return None
    label = json.loads(path.read_text(encoding="utf-8"))["documents"].get(pdf.name)
    return None if label is None else to_extracted(RawDocument.model_validate(label))


def _read_pdf(path: Path) -> bytes:
    data = path.read_bytes()
    if len(data) > MAX_FILE_BYTES:
        raise ValueError(f"{path}: 10MB보다 큽니다")
    if not data.startswith(b"%PDF-"):
        raise ValueError(f"{path}: PDF 파일이 아닙니다")
    return data


def _print_estimate(model: str, count: int) -> None:
    print(f"모델 {model}, 프롬프트 {PROMPT_VERSION}, 문서 {count}개")
    price = PRICES.get(model)
    if price is None:
        print("예상 비용: 이 모델의 요금을 모릅니다")
        return
    expected = price.cost(ASSUMED_INPUT_TOKENS, ASSUMED_OUTPUT_TOKENS) * count
    worst = price.cost(ASSUMED_INPUT_TOKENS, MAX_OUTPUT_TOKENS) * count * MAX_ATTEMPTS
    print(f"예상 비용 (유료 등급, 토큰 수는 가정): 약 ${expected:.3f}, 최대 약 ${worst:.3f}")


def _print_usage(model: str, attempts: Sequence[Attempt]) -> None:
    responses = [attempt.response for attempt in attempts if attempt.response is not None]
    input_tokens = sum(response.usage.input_tokens for response in responses)
    output_tokens = sum(response.usage.output_tokens for response in responses)
    seconds = sum(attempt.seconds for attempt in attempts)
    price = PRICES.get(model)
    cost: Decimal | None = price.cost(input_tokens, output_tokens) if price else None
    print(
        f"  시도 {len(attempts)}회, {seconds:.1f}초, 입력 {input_tokens} / 출력 {output_tokens}토큰"
        + (f", 유료 등급이라면 ${cost:.4f}" if cost is not None else "")
    )


def _print_comparison(title: str, result: tuple[int, int, list[str]]) -> None:
    correct, total, diffs = result
    print(f"  {title}: {total}개 중 {correct}개 일치")
    for diff in diffs:
        print(f"    - {diff}")


def _save(folder: Path, pdf: Path, model: str, raw: dict[str, Any]) -> None:
    folder = folder / model
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{pdf.parent.name}_{pdf.stem}.json"
    content = {"model": model, "prompt_version": PROMPT_VERSION, "response": raw}
    text = json.dumps(content, ensure_ascii=False, indent=2)
    path.write_text(text + "\n", encoding="utf-8", newline="\n")
    print(f"  응답 저장: {path}")


def main(
    argv: Sequence[str] | None = None,
    make_client: Callable[[str, str], LlmClient] = create_client,
) -> int:
    """모두 추출했고 완료 기준의 값이 정답과 같으면 0, 아니면 1을 돌려준다."""
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="서류 추출")
    parser.add_argument("pdfs", nargs="+", type=Path)
    parser.add_argument("--model", help="없으면 EXTRACTION_MODEL, 그것도 없으면 기본 모델")
    parser.add_argument("--yes", action="store_true", help="비용을 확인했으니 실제로 호출한다")
    parser.add_argument("--save", type=Path, help="원본 응답을 저장할 폴더. 모델별로 나눠 저장한다")
    args = parser.parse_args(argv)

    try:
        model = args.model or os.environ.get("EXTRACTION_MODEL") or DEFAULT_MODEL
        key = key_name(model)
        files = [(path, _read_pdf(path)) for path in args.pdfs]
    except (OSError, ValueError) as error:
        print(f"실행할 수 없습니다: {error}", file=sys.stderr)
        return 1

    _print_estimate(model, len(files))
    if not args.yes:
        print("호출하지 않았습니다. 실제로 호출하려면 --yes를 붙이세요.")
        return 0
    api_key = os.environ.get(key)
    if not api_key:
        print(f"{key}가 없습니다. .env에 넣어 주세요.", file=sys.stderr)
        return 1

    client = make_client(api_key, model)
    passed = True
    for path, data in files:
        print(f"\n{path}")
        try:
            result = extract(client, data)
        except ExtractionError as error:
            passed = False
            print(f"  실패: {error}")
            _print_usage(model, error.attempts)
            continue
        _print_usage(model, result.attempts)
        if args.save:
            _save(args.save, path, model, result.response.raw)
        label = load_label(path)
        if label is None:
            print(result.document.raw.model_dump_json(indent=2))
            continue
        required = compare(result.document, label)
        _print_comparison("수량·단위·단가·금액", required)
        _print_comparison("그 밖의 값", compare_others(result.document, label))
        passed = passed and required[0] == required[1]
    return 0 if passed else 1


if __name__ == "__main__":
    # 윈도우에서 출력을 파일로 넘길 때 표현할 수 없는 글자 때문에 멈추지 않게 한다
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="backslashreplace")
    sys.exit(main())
