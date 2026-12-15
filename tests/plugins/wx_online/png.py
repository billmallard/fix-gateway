"""A minimal PNG writer for the radar tests: 8-bit paletted, one filter
type per row."""

import struct
import zlib

import numpy as np


def _chunk(kind, body):
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


def _filter(row, prev, f):
    if f == 0:
        return row
    if f == 1:
        return (row - np.r_[np.uint8(0), row[:-1]]).astype(np.uint8)
    if f == 2:
        return (row - prev).astype(np.uint8)
    raise ValueError("filter %d not written" % f)


def write(pixels, filters=None, level=1):
    """PNG bytes of pixels (rows x cols uint8); filters is one filter type
    per row (0 None, 1 Sub, 2 Up), all 0 if None."""
    pixels = np.asarray(pixels, dtype=np.uint8)
    height, width = pixels.shape
    if filters is None:
        filters = [0] * height
    parts = []
    prev = np.zeros(width, dtype=np.uint8)
    for r in range(height):
        f = filters[r]
        parts.append(bytes([f]) + _filter(pixels[r], prev, f).tobytes())
        prev = pixels[r]
    return (b"\x89PNG\r\n\x1a\n"
            + _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 3, 0, 0, 0))
            + _chunk(b"PLTE", bytes(768))
            + _chunk(b"IDAT", zlib.compress(b"".join(parts), level))
            + _chunk(b"IEND", b""))
