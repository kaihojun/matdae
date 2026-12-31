"""올린 파일의 검사와 저장. 확장자와 실제 내용을 모두 본다."""

import struct
import uuid
from io import BytesIO
from pathlib import Path

from pypdf import PdfReader

from app.llm.base import PDF

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_PAGES = 5
# https://platform.claude.com/docs/en/build-with-claude/vision (2026-12-31 확인)
# 사진은 base64로 바꾼 크기가 10MB까지다. 바꾸면 4/3배가 된다.
MAX_IMAGE_BYTES = 7_500_000
MAX_IMAGE_SIDE = 8000

JPEG = "image/jpeg"
PNG = "image/png"
EXTENSIONS = {".pdf": PDF, ".jpg": JPEG, ".jpeg": JPEG, ".png": PNG}
SIGNATURES = {PDF: b"%PDF-", JPEG: b"\xff\xd8\xff", PNG: b"\x89PNG\r\n\x1a\n"}
STORED_EXTENSIONS = {PDF: ".pdf", JPEG: ".jpg", PNG: ".png"}


class FileError(ValueError):
    """받을 수 없는 파일."""


class FileTooLarge(FileError):
    pass


class FileTypeError(FileError):
    pass


def check_file(name: str, data: bytes) -> str:
    """받을 수 있으면 파일 형식을 돌려주고, 아니면 FileError를 낸다."""
    if not data:
        raise FileError("빈 파일입니다")
    if len(data) > MAX_FILE_BYTES:
        raise FileTooLarge("파일은 10MB까지 올릴 수 있습니다")
    media_type = EXTENSIONS.get(Path(name).suffix.lower())
    if media_type is None:
        raise FileTypeError("PDF, JPG, PNG만 올릴 수 있습니다")
    if not data.startswith(SIGNATURES[media_type]):
        raise FileTypeError("파일의 내용이 확장자와 다릅니다")
    if media_type == PDF:
        _check_pdf(data)
    else:
        _check_image(data, media_type)
    return media_type


def _check_pdf(data: bytes) -> None:
    try:
        reader = PdfReader(BytesIO(data))
        encrypted = reader.is_encrypted
        pages = 0 if encrypted else len(reader.pages)
    except Exception as error:  # 깨진 PDF에서 나는 오류의 종류가 정해져 있지 않다
        raise FileError("PDF를 열 수 없습니다") from error
    if encrypted:
        raise FileError("암호가 걸린 PDF는 읽을 수 없습니다")
    if pages == 0:
        raise FileError("PDF에 쪽이 없습니다")
    if pages > MAX_PAGES:
        raise FileError(f"{MAX_PAGES}쪽까지 올릴 수 있습니다 (이 파일은 {pages}쪽)")


def _check_image(data: bytes, media_type: str) -> None:
    if len(data) > MAX_IMAGE_BYTES:
        raise FileTooLarge("사진은 7.5MB까지 올릴 수 있습니다")
    size = _png_size(data) if media_type == PNG else _jpeg_size(data)
    if size is None or 0 in size:
        raise FileError("사진을 열 수 없습니다")
    if max(size) > MAX_IMAGE_SIDE:
        raise FileError(f"사진의 가로와 세로는 {MAX_IMAGE_SIDE}픽셀까지입니다")


def _png_size(data: bytes) -> tuple[int, int] | None:
    if len(data) < 24 or data[12:16] != b"IHDR":
        return None
    width, height = struct.unpack(">II", data[16:24])
    return width, height


def _jpeg_size(data: bytes) -> tuple[int, int] | None:
    """크기가 적힌 SOF 구간을 찾는다."""
    position = 2
    while position + 9 <= len(data) and data[position] == 0xFF:
        marker = data[position + 1]
        if marker == 0xFF:  # 구간 사이를 채우는 값
            position += 1
            continue
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            height, width = struct.unpack(">HH", data[position + 5 : position + 9])
            return width, height
        position += 2 + int.from_bytes(data[position + 2 : position + 4])
    return None


def save_file(folder: Path, data: bytes, media_type: str) -> str:
    """임의의 이름으로 저장하고 그 이름을 돌려준다."""
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex}{STORED_EXTENSIONS[media_type]}"
    (folder / name).write_bytes(data)
    return name
