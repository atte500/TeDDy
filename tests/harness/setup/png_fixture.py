"""Deterministic, in-repo PNG builder for the test harness.

Builds a minimal truecolour PNG as raw bytes by writing the signature plus
IHDR, IDAT, and IEND chunks with hand-computed CRCs. No binary fixture is
committed and no imaging library is required, so the same bytes round-trip
through a stdlib ``zlib`` decode and are accepted by any PNG validator or
vision API.
"""

from __future__ import annotations

import struct
import zlib

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
DEFAULT_PNG_WIDTH = 2
DEFAULT_PNG_HEIGHT = 2


def _chunk(tag: bytes, payload: bytes) -> bytes:
    """Wrap ``payload`` in a length-prefixed, CRC-suffixed PNG chunk."""
    crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
    return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)


def build_minimal_png(
    width: int = DEFAULT_PNG_WIDTH, height: int = DEFAULT_PNG_HEIGHT
) -> bytes:
    """Return a valid ``width`` x ``height`` solid-red RGB PNG.

    A truecolour image is used so the payload is unambiguous without a palette.
    Each scanline carries the ``None`` filter byte followed by raw RGB triplets,
    so the compressed IDAT decompresses back to the declared dimensions.
    """
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + b"\xff\x00\x00" * width for _ in range(height))
    idat = zlib.compress(raw, level=9)
    return (
        PNG_SIGNATURE
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", idat)
        + _chunk(b"IEND", b"")
    )
