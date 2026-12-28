"""Keep an image upright after its EXIF block is removed.

Phones usually store a portrait photo sideways plus an EXIF Orientation tag.
Dropping the whole EXIF block therefore makes the cleaned photo appear
rotated. When a non-default orientation is present, the cleaners replace the
EXIF block with the smallest valid one: a single Orientation tag, nothing
else (no device, date, GPS, software or thumbnail).
"""

from __future__ import annotations

EXIF_PREFIX = b"Exif\x00\x00"
_ORIENTATION = 0x0112


def build(orientation: int) -> bytes:
    """Return a TIFF block that holds only the Orientation tag."""
    return (
        b"MM\x00\x2a\x00\x00\x00\x08"  # big-endian TIFF, IFD0 at offset 8
        b"\x00\x01"  # one entry
        b"\x01\x12\x00\x03\x00\x00\x00\x01" + orientation.to_bytes(2, "big") + b"\x00\x00"
        b"\x00\x00\x00\x00"  # no further IFD
    )


def read(payload: bytes) -> int | None:
    """Return the IFD0 orientation (1 to 8), or None if absent or malformed."""
    tiff = payload.removeprefix(EXIF_PREFIX)
    order = {b"II*\x00": "little", b"MM\x00*": "big"}.get(tiff[:4])
    if order is None or len(tiff) < 8:
        return None
    start = int.from_bytes(tiff[4:8], order)
    if start + 2 > len(tiff):
        return None
    for i in range(int.from_bytes(tiff[start : start + 2], order)):
        entry = tiff[start + 2 + 12 * i : start + 14 + 12 * i]
        if len(entry) < 12:
            return None
        if int.from_bytes(entry[:2], order) == _ORIENTATION:
            value = int.from_bytes(entry[8:10], order)
            return value if 1 <= value <= 8 else None
    return None


def minimal(payload: bytes) -> bytes | None:
    """Orientation-only replacement for an EXIF payload, or None to drop it."""
    value = read(payload)
    if value is None or value == 1:
        return None
    prefix = EXIF_PREFIX if payload.startswith(EXIF_PREFIX) else b""
    return prefix + build(value)


def is_minimal(payload: bytes) -> bool:
    """True when the payload is exactly the block this module writes."""
    return minimal(payload) == payload
