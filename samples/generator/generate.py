"""샘플 PDF와 정답을 만든다.

backend/에서 실행한다: uv run python ../samples/generator/generate.py test2
양식만 미리 보려면 preview, PDF 없이 정답만 다시 쓰려면 --labels-only를 붙인다.
처음 한 번은 브라우저가 필요하다: uv run playwright install chromium --only-shell
"""

import argparse
import json
from collections.abc import Iterable
from pathlib import Path

from data import CHECK_SETS, Document, preview_document
from layouts import LAYOUTS, to_html
from playwright.sync_api import sync_playwright
from render import to_labels
from scenarios import all_sets

SAMPLES = Path(__file__).resolve().parents[1]


def write_pdfs(files: Iterable[tuple[Path, Document]]) -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        for path, doc in files:
            path.parent.mkdir(parents=True, exist_ok=True)
            page.set_content(to_html(doc))
            page.pdf(path=path, prefer_css_page_size=True, print_background=True)
            print(path.relative_to(SAMPLES))
        browser.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="샘플 PDF와 정답 생성")
    parser.add_argument("groups", nargs="+", choices=("dev", "test", "test2", "check", "preview"))
    parser.add_argument("--labels-only", action="store_true", help="PDF는 그대로 두고 정답만 쓴다")
    args = parser.parse_args()

    files: list[tuple[Path, Document]] = []
    if "preview" in args.groups:
        files += [(SAMPLES / "preview" / f"{name}.pdf", preview_document(name)) for name in LAYOUTS]
    for group, samples in (all_sets() | {"check": CHECK_SETS}).items():
        if group not in args.groups:
            continue
        for sample in samples:
            folder = SAMPLES / group / sample.name
            folder.mkdir(parents=True, exist_ok=True)
            labels = json.dumps(to_labels(sample), ensure_ascii=False, indent=2)
            (folder / "labels.json").write_text(labels + "\n", encoding="utf-8", newline="\n")
            files += [(folder / f"{doc.doc_type}.pdf", doc) for doc in sample.documents]
    if not args.labels_only:
        write_pdfs(files)


if __name__ == "__main__":
    main()
