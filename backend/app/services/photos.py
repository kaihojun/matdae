"""사진에서 찍은 위치, 시각, 기기 이름 같은 부가 정보를 지운다.

다시 압축하지 않고 필요한 구간만 골라 옮기므로 화질이 그대로다.
"""

import re
import struct

from app.services.files import JPEG, PNG, FileError

BROKEN = "사진을 열 수 없습니다"
_EXIF = b"Exif\0\0"
# 압축된 그림 자료에서 다음 구간의 시작. FF00과 FFD0~FFD7은 그림 자료의 일부다
_NEXT_MARKER = re.compile(rb"\xff[^\x00\xd0-\xd7\xff]")
# 그림을 그리는 데 필요한 것만 남긴다. 글, 시각, Exif는 여기에 없다
_PNG_CHUNKS = {
    b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"gAMA",
    b"cHRM", b"sRGB", b"iCCP", b"cICP", b"sBIT", b"bKGD", b"pHYs",
}  # fmt: skip


def remove_metadata(data: bytes, media_type: str) -> bytes:
    """사진이 아니면 그대로 돌려준다."""
    if media_type == JPEG:
        return _clean_jpeg(data)
    return _clean_png(data) if media_type == PNG else data


def _clean_jpeg(data: bytes) -> bytes:
    parts: list[bytes] = []
    orientation: int | None = None
    scanned = False
    position = 2
    while position + 2 <= len(data):
        if data[position] != 0xFF:
            raise FileError(BROKEN)
        marker = data[position + 1]
        if marker == 0xFF:  # 구간 사이를 채우는 값
            position += 1
            continue
        if marker == 0xD9:  # 그림의 끝. 뒤에 덧붙은 다른 사진에도 위치가 있으므로 버린다
            break
        end = position + 2 + int.from_bytes(data[position + 2 : position + 4])
        if end < position + 4 or end > len(data):
            raise FileError(BROKEN)
        segment, content = data[position:end], data[position + 4 : end]
        if marker == 0xDA:
            found = _NEXT_MARKER.search(data, end)
            end = found.start() if found else len(data)
            segment, scanned = data[position:end], True
        elif marker == 0xE1 and content.startswith(_EXIF):
            orientation = orientation or _orientation(content[len(_EXIF) :])
        if _keeps(marker, content):
            parts.append(segment)
        position = end
    if not scanned:
        raise FileError(BROKEN)
    # JFIF 구간은 맨 앞에 있어야 한다
    first = 1 if parts[0][1] == 0xE0 else 0
    if orientation is not None:
        parts.insert(first, _orientation_segment(orientation))
    return b"\xff\xd8" + b"".join(parts) + b"\xff\xd9"


def _keeps(marker: int, content: bytes) -> bool:
    if marker == 0xE0:
        return content.startswith(b"JFIF\0")
    if marker == 0xE2:
        return content.startswith(b"ICC_PROFILE\0")
    if marker == 0xEE:
        return content.startswith(b"Adobe")
    # 나머지 APP 구간(E1~EF)과 설명(FE)에는 위치나 글이 들어갈 수 있다
    return not (0xE0 <= marker <= 0xEF or marker == 0xFE)


def _orientation(tiff: bytes) -> int | None:
    """사진을 어느 쪽으로 돌려서 봐야 하는지. 1~8."""
    order = {b"II": "<", b"MM": ">"}.get(tiff[:2])
    if order is None:
        return None
    try:
        [start] = struct.unpack_from(f"{order}I", tiff, 4)
        [count] = struct.unpack_from(f"{order}H", tiff, start)
        for number in range(count):
            tag, kind, _, value = struct.unpack_from(f"{order}HHIH", tiff, start + 2 + number * 12)
            if (tag, kind) == (0x0112, 3):
                return value if 1 <= value <= 8 else None
    except struct.error:
        pass
    return None


def _orientation_segment(value: int) -> bytes:
    tiff = struct.pack(">2sHIHHHIHHI", b"MM", 42, 8, 1, 0x0112, 3, 1, value, 0, 0)
    return b"\xff\xe1" + struct.pack(">H", 2 + len(_EXIF) + len(tiff)) + _EXIF + tiff


def _clean_png(data: bytes) -> bytes:
    parts = [data[:8]]
    position = 8
    while position + 12 <= len(data):
        end = position + 12 + int.from_bytes(data[position : position + 4])
        kind = data[position + 4 : position + 8]
        if end > len(data):
            break
        if kind in _PNG_CHUNKS:
            parts.append(data[position:end])
        if kind == b"IEND":
            return b"".join(parts)
        position = end
    raise FileError(BROKEN)
