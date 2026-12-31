"""올린 파일의 검사."""

import struct
from io import BytesIO
from pathlib import Path

import pytest
from conftest import SAMPLES
from pypdf import PdfWriter

from app.services.files import (
    MAX_FILE_BYTES,
    MAX_IMAGE_BYTES,
    FileError,
    FileTooLarge,
    FileTypeError,
    check_file,
    save_file,
)


def pdf(pages: int = 1, password: str | None = None) -> bytes:
    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(100, 100)
    if password:
        writer.encrypt(password, algorithm="RC4-128")
    buffer = BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def png(width: int = 1200, height: int = 1600) -> bytes:
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sII", 13, b"IHDR", width, height)


def jpeg(width: int = 1200, height: int = 1600) -> bytes:
    """촬영 정보 구간 뒤에 크기가 나오는 JPEG의 앞부분."""
    exif = b"\xff\xe1" + struct.pack(">H", 10) + b"\xff\xc0Exif\0\0"
    return b"\xff\xd8" + exif + b"\xff\xff\xc0" + struct.pack(">HBHH", 11, 8, height, width)


@pytest.mark.parametrize(
    ("name", "data", "expected"),
    [
        ("발주서.pdf", pdf(5), "application/pdf"),
        ("발주서.PDF", pdf(), "application/pdf"),
        ("사진.jpg", jpeg(), "image/jpeg"),
        ("사진.JPEG", jpeg(8000, 6000), "image/jpeg"),
        ("사진.png", png(), "image/png"),
    ],
)
def test_accepts(name: str, data: bytes, expected: str) -> None:
    assert check_file(name, data) == expected


def test_accepts_every_sample() -> None:
    samples = sorted(SAMPLES.parent.glob("*/*/*.pdf"))
    assert len(samples) >= 100
    assert {check_file(path.name, path.read_bytes()) for path in samples} == {"application/pdf"}


@pytest.mark.parametrize(
    ("name", "data", "error", "message"),
    [
        ("a.pdf", b"", FileError, "빈 파일"),
        ("a.pdf", b"%PDF-" + b"0" * MAX_FILE_BYTES, FileTooLarge, "10MB"),
        ("a.jpg", jpeg() + b"0" * MAX_IMAGE_BYTES, FileTooLarge, "7.5MB"),
        ("a.gif", b"GIF89a", FileTypeError, "PDF, JPG, PNG"),
        ("a", pdf(), FileTypeError, "PDF, JPG, PNG"),
        ("a.pdf.exe", pdf(), FileTypeError, "PDF, JPG, PNG"),
        ("a.pdf", b"MZ\x90", FileTypeError, "확장자와 다릅니다"),
        ("a.jpg", png(), FileTypeError, "확장자와 다릅니다"),
        ("a.pdf", pdf(6), FileError, "6쪽"),
        ("a.pdf", pdf(1, "secret"), FileError, "암호"),
        ("a.pdf", b"%PDF-1.7 broken", FileError, "열 수 없습니다"),
        ("a.png", png()[:20], FileError, "열 수 없습니다"),
        ("a.png", png(0, 10), FileError, "열 수 없습니다"),
        ("a.png", png(8001, 10), FileError, "8000픽셀"),
        ("a.jpg", jpeg(10, 8001), FileError, "8000픽셀"),
        ("a.jpg", b"\xff\xd8\xff\xd9", FileError, "열 수 없습니다"),
    ],
)
def test_rejects(name: str, data: bytes, error: type[FileError], message: str) -> None:
    with pytest.raises(error, match=message):
        check_file(name, data)


def test_saved_name_is_random(tmp_path: Path) -> None:
    names = {save_file(tmp_path / "새 폴더", b"data", "image/jpeg") for _ in range(2)}
    assert len(names) == 2
    for name in names:
        assert len(name) == 36 and name.endswith(".jpg")
        assert (tmp_path / "새 폴더" / name).read_bytes() == b"data"
