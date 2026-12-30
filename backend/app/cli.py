"""명령줄 도구.

extract: PDF를 AI로 읽고 정답과 비교한다. --yes가 없으면 예상 비용만 보여준다.
compare: 저장해 둔 응답으로 발주서와 거래명세서를 대조한다. AI를 호출하지 않는다.
"""

import argparse
import io
import json
import os
import sys
import unicodedata
from collections.abc import Callable, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.core.reconcile import LineResult, Reconciliation, ResultCode, reconcile
from app.core.schema import DocumentType, ExtractedDocument, RawDocument, to_extracted
from app.core.validation import Check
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
BACKEND = Path(__file__).resolve().parents[1]
DEFAULT_SAMPLE = BACKEND.parent / "samples" / "check" / "baseline"
DEFAULT_RESPONSES = BACKEND / "tests" / "fixtures"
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


RESULT_NAMES = {
    ResultCode.MATCH: "일치",
    ResultCode.QTY_DIFF: "수량 다름",
    ResultCode.PRICE_DIFF: "단가 다름",
    ResultCode.MISSING: "명세서에 없음",
    ResultCode.EXTRA: "발주하지 않은 품목",
    ResultCode.UNIT_CHECK: "단위가 달라 확인 필요",
    ResultCode.AMOUNT_ERROR: "계산이 맞지 않음, 원본 확인",
}
CHECK_NAMES = {
    Check.LINE_AMOUNT: "수량×단가",
    Check.SUPPLY_SUM: "품목 금액의 합",
    Check.TOTAL: "공급가액+세액",
    Check.TAX: "공급가액의 10%",
}
FIELD_NAMES = {"quantity": "수량", "unit_price": "단가", "item_name": "품목명"}


def _number(value: Decimal | None) -> str:
    return "?" if value is None else f"{value:,f}"


def pad_text(text: str, width: int) -> str:
    """한글은 화면에서 두 칸을 차지하므로 그만큼 빼고 채운다."""
    return text + " " * (width - text_width(text))


def text_width(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(char) in "WF" else 1 for char in text)


def _describe_codes(
    line: LineResult, order: ExtractedDocument, statement: ExtractedDocument
) -> str:
    parts = []
    for code in line.codes:
        text = RESULT_NAMES[code]
        if line.order_line and line.statement_line:
            a, b = order.lines[line.order_line - 1], statement.lines[line.statement_line - 1]
            if code is ResultCode.QTY_DIFF:
                text += f" ({_number(a.quantity)} → {_number(b.quantity)})"
            elif code is ResultCode.PRICE_DIFF:
                text += f" ({_number(a.unit_price)} → {_number(b.unit_price)})"
            elif code is ResultCode.UNIT_CHECK:
                text += f" ({a.raw.unit} / {b.raw.unit})"
        parts.append(text)
    parts += [f"{FIELD_NAMES[name]}을 읽지 못함" for name in line.unchecked]
    return ", ".join(parts)


def format_comparison(
    result: Reconciliation, order: ExtractedDocument, statement: ExtractedDocument
) -> str:
    def name(document: ExtractedDocument, number: int | None) -> str:
        if number is None:
            return "-"
        raw = document.lines[number - 1].raw
        return " ".join(text for text in (raw.item_name, raw.spec) if text) or "(이름 없음)"

    rows = [("발주서", "거래명세서", "결과")]
    rows += [
        (
            name(order, line.order_line),
            name(statement, line.statement_line),
            _describe_codes(line, order, statement),
        )
        for line in result.lines
    ]
    rows += [
        (name(order, pair.order_line), name(statement, pair.statement_line), "같은 품목인지 확인")
        for pair in result.candidates
    ]
    widths = [max(text_width(row[column]) for row in rows) for column in (0, 1)]
    output = [f"{pad_text(a, widths[0])}  {pad_text(b, widths[1])}  {text}" for a, b, text in rows]
    output.insert(1, "-" * max(map(text_width, output)))

    output.append("")
    for title, document, validation in (
        ("발주서", order, result.order_validation),
        ("거래명세서", statement, result.statement_validation),
    ):
        output.append(
            f"{title}: 공급가액 {_number(document.supply_amount)}"
            f" / 세액 {_number(document.tax_amount)} / 합계 {_number(document.total_amount)}"
        )
        for error in validation.errors:
            where = f"{error.line}행 " if error.line else ""
            output.append(
                f"  계산이 맞지 않음: {where}{CHECK_NAMES[error.check]}"
                f" = {_number(error.expected)}, 문서에는 {_number(error.actual)}"
            )
        for check, number in validation.skipped:
            where = f"{number}행 " if number else ""
            output.append(f"  값이 없어 확인하지 못함: {where}{CHECK_NAMES[check]}")
    review = sum(line.codes != (ResultCode.MATCH,) or bool(line.unchecked) for line in result.lines)
    review += len(result.candidates)
    output.append("")
    if not result.needs_review:
        output.append("모두 일치합니다.")
    elif review:
        output.append(f"확인할 항목이 {review}개 있습니다.")
    else:
        output.append("품목은 일치하지만 확인할 것이 있습니다.")
    return "\n".join(output)


def saved_answer(path: Path) -> str:
    """저장한 응답에서 AI의 답만 꺼낸다. 응답 모양은 모델마다 다르다."""
    raw = json.loads(path.read_text(encoding="utf-8"))["response"]
    if "output_text" in raw:
        return str(raw["output_text"])
    return "".join(block["text"] for block in raw["content"] if block["type"] == "text")


def _load_for_compare(args: argparse.Namespace, doc_type: DocumentType) -> ExtractedDocument:
    pdf = args.folder / f"{doc_type}.pdf"
    if args.labels:
        label = load_label(pdf)
        if label is None:
            raise ValueError(f"정답이 없습니다: {pdf}")
        return label
    path = args.responses / args.model / f"{pdf.parent.resolve().name}_{pdf.stem}.json"
    if not path.exists():
        raise ValueError(
            f"저장된 응답이 없습니다: {path}\n정답 데이터로 보려면 --labels를 붙이세요"
        )
    return to_extracted(RawDocument.model_validate_json(saved_answer(path)))


def run_compare(args: argparse.Namespace) -> int:
    """대조했으면 차이가 있어도 0, 읽을 수 없으면 1을 돌려준다."""
    try:
        order = _load_for_compare(args, DocumentType.PURCHASE_ORDER)
        statement = _load_for_compare(args, DocumentType.DELIVERY_STATEMENT)
        result = reconcile(order, statement)
    except (OSError, ValueError) as error:
        print(f"비교할 수 없습니다: {error}", file=sys.stderr)
        return 1
    source = "정답 데이터" if args.labels else f"저장된 {args.model} 응답"
    print(f"{args.folder.resolve().name} ({source})\n")
    print(format_comparison(result, order, statement))
    return 0


def main(
    argv: Sequence[str] | None = None,
    make_client: Callable[[str, str], LlmClient] = create_client,
) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="Matdae 명령줄 도구")
    commands = parser.add_subparsers(dest="command", required=True)

    extract_parser = commands.add_parser("extract", help="PDF를 AI로 읽고 정답과 비교")
    extract_parser.add_argument("pdfs", nargs="+", type=Path)
    extract_parser.add_argument("--model", help="없으면 EXTRACTION_MODEL, 그것도 없으면 기본 모델")
    extract_parser.add_argument(
        "--yes", action="store_true", help="비용을 확인했으니 실제로 호출한다"
    )
    extract_parser.add_argument(
        "--save", type=Path, help="원본 응답을 저장할 폴더. 모델별로 나눠 저장한다"
    )

    compare_parser = commands.add_parser("compare", help="두 서류를 대조 (AI 호출 없음)")
    compare_parser.add_argument(
        "folder", nargs="?", type=Path, default=DEFAULT_SAMPLE, help="샘플 폴더"
    )
    compare_parser.add_argument("--model", default=DEFAULT_MODEL, help="어느 모델의 응답을 쓸지")
    compare_parser.add_argument("--responses", type=Path, default=DEFAULT_RESPONSES)
    compare_parser.add_argument(
        "--labels", action="store_true", help="AI 응답 대신 정답 데이터를 쓴다"
    )

    args = parser.parse_args(argv)
    return run_compare(args) if args.command == "compare" else run_extract(args, make_client)


def run_extract(args: argparse.Namespace, make_client: Callable[[str, str], LlmClient]) -> int:
    """모두 추출했고 완료 기준의 값이 정답과 같으면 0, 아니면 1을 돌려준다."""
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
