"""샘플 PDF와 정답을 만든다.

backend/에서 실행한다: uv run python ../samples/generator/generate.py
처음 한 번은 브라우저가 필요하다: uv run playwright install chromium --only-shell
"""

import json
from pathlib import Path

from data import ALL_SETS
from playwright.sync_api import sync_playwright
from render import to_html, to_labels

OUTPUT_DIR = Path(__file__).resolve().parents[1] / "dev"


def main() -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        for sample in ALL_SETS:
            folder = OUTPUT_DIR / sample.name
            folder.mkdir(parents=True, exist_ok=True)
            for doc in sample.documents:
                page.set_content(to_html(doc))
                path = folder / f"{doc.doc_type}.pdf"
                page.pdf(path=path, prefer_css_page_size=True, print_background=True)
                print(path.relative_to(OUTPUT_DIR.parent))
            labels = json.dumps(to_labels(sample), ensure_ascii=False, indent=2)
            (folder / "labels.json").write_text(labels + "\n", encoding="utf-8", newline="\n")
        browser.close()


if __name__ == "__main__":
    main()
