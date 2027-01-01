"""사진의 부가 정보 지우기."""

import struct
import zlib

import pytest

from app.services.files import JPEG, PDF, PNG, FileError, check_file
from app.services.photos import remove_metadata

GPS = b"37.5665N-126.9780E"
SCAN = b"\xff\xda" + struct.pack(">H", 4) + b"\0\0" + b"\x12\xff\x00\x34\xff\xd0\x56"


def segment(marker: int, content: bytes) -> bytes:
    return bytes([0xFF, marker]) + struct.pack(">H", len(content) + 2) + content


def exif(orientation: int = 6, order: str = "<") -> bytes:
    """회전 정보와 위치가 든 촬영 정보."""
    head = struct.pack(f"{order}2sHI", b"II" if order == "<" else b"MM", 42, 8)
    entry = struct.pack(f"{order}HHHIHH", 1, 0x0112, 3, 1, orientation, 0)
    return segment(0xE1, b"Exif\0\0" + head + entry + b"\0\0\0\0" + GPS)


JFIF = segment(0xE0, b"JFIF\0" + bytes(9))
ICC = segment(0xE2, b"ICC_PROFILE\0" + b"color")
TABLE = segment(0xDB, bytes(65))
SIZE = segment(0xC0, struct.pack(">BHHB", 8, 1600, 1200, 0))


def photo(*extra: bytes, scan: bytes = SCAN, end: bytes = b"\xff\xd9") -> bytes:
    return b"\xff\xd8" + b"".join(extra or (exif(),)) + TABLE + SIZE + scan + end


def rotation(value: int) -> bytes:
    return struct.pack(">HHIH", 0x0112, 3, 1, value)


@pytest.mark.parametrize("order", ["<", ">"])
def test_jpeg_keeps_only_rotation(order: str) -> None:
    extra = (
        JFIF,
        exif(6, order),
        segment(0xE1, b"http://ns.adobe.com/xap/1.0/\0" + GPS),
        ICC,
        segment(0xE2, b"MPF\0" + GPS),
        segment(0xED, GPS),
        segment(0xFE, GPS),
    )
    cleaned = remove_metadata(photo(*extra, end=b"\xff\xd9" + photo()), JPEG)
    assert GPS not in cleaned and cleaned.count(rotation(6)) == 1
    # 그림 자료와 색 정보는 그대로다
    assert cleaned.startswith(b"\xff\xd8" + JFIF)
    assert cleaned.endswith(ICC + TABLE + SIZE + SCAN + b"\xff\xd9")
    assert check_file("a.jpg", cleaned) == JPEG
    assert remove_metadata(cleaned, JPEG) == cleaned


@pytest.mark.parametrize("extra", [JFIF, exif(0), exif(9), segment(0xE1, b"Exif\0\0II*\0\xff")])
def test_jpeg_without_usable_rotation(extra: bytes) -> None:
    cleaned = remove_metadata(photo(extra), JPEG)
    assert b"Exif" not in cleaned and cleaned.endswith(TABLE + SIZE + SCAN + b"\xff\xd9")


def test_progressive_jpeg_keeps_every_scan() -> None:
    scans = SCAN + segment(0xC4, b"table") + SCAN
    hidden = SCAN + segment(0xFE, GPS) + segment(0xC4, b"table") + SCAN
    assert remove_metadata(photo(JFIF, scan=hidden), JPEG) == photo(JFIF, scan=scans)


@pytest.mark.parametrize(
    "data",
    [
        photo(scan=b""),
        b"\xff\xd8" + TABLE + b"broken",
        b"\xff\xd8\xff\xe1\xff\xff",
        b"\xff\xd8\xff\xe1\x00\x00" + SCAN,
    ],
)
def test_broken_jpeg(data: bytes) -> None:
    with pytest.raises(FileError, match="열 수 없습니다"):
        remove_metadata(data, JPEG)


def chunk(kind: bytes, content: bytes = b"") -> bytes:
    return (
        struct.pack(">I", len(content))
        + kind
        + content
        + struct.pack(">I", zlib.crc32(kind + content))
    )


def test_png_keeps_only_picture() -> None:
    start = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">II5B", 1, 1, 8, 0, 0, 0, 0))
    picture = chunk(b"IDAT", zlib.compress(b"\0\0")) + chunk(b"IEND")
    extra = b"".join(chunk(kind, GPS) for kind in (b"eXIf", b"tEXt", b"iTXt", b"zTXt", b"tIME"))
    assert remove_metadata(start + extra + picture + GPS, PNG) == start + picture
    with pytest.raises(FileError, match="열 수 없습니다"):
        remove_metadata(start + picture[:-4], PNG)


def test_pdf_is_untouched() -> None:
    assert remove_metadata(b"%PDF-" + GPS, PDF) == b"%PDF-" + GPS
