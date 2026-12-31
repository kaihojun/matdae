"""연습 모드가 저장된 응답을 빠짐없이 읽는지 확인한다."""

import pytest
from conftest import SAMPLES

from app.llm.base import FatalLlmError, extract
from app.llm.practice import PracticeClient


def test_every_evaluation_sample_can_be_read() -> None:
    client = PracticeClient()
    folders = [SAMPLES / "baseline"]
    for split in ("dev", "test", "test2"):
        folders += sorted((SAMPLES.parent / split).iterdir())
    pdfs = [pdf for folder in folders for pdf in sorted(folder.glob("*.pdf"))]
    assert len(pdfs) == 102
    for pdf in pdfs:
        result = extract(client, pdf.read_bytes())
        assert result.document.raw.doc_type == pdf.stem and result.document.lines


def test_unknown_file_is_refused() -> None:
    with pytest.raises(FatalLlmError, match="연습 모드"):
        PracticeClient().generate(b"%PDF-")
