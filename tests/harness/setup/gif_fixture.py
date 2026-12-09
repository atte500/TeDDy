"""Deterministic, in-repo GIF builder for the test harness.

Builds a structurally valid still or animated GIF as raw bytes: signature,
logical screen descriptor, a shared global colour table, one image descriptor
per frame carrying a data sub-block, and a trailer. No binary fixture is
committed and no imaging library is required, so the same bytes can be walked
block by block to prove the frame count.
"""

from __future__ import annotations

import struct

GIF_HEADER = b"GIF89a"
DEFAULT_GIF_WIDTH = 2
DEFAULT_GIF_HEIGHT = 2
_GLOBAL_COLOUR_TABLE_FLAG = 0x80
_LZW_MIN_CODE_SIZE = 2


def build_gif(
    frame_count: int = 1,
    width: int = DEFAULT_GIF_WIDTH,
    height: int = DEFAULT_GIF_HEIGHT,
) -> bytes:
    """Return a GIF with ``frame_count`` frames of ``width`` x ``height``.

    A two-entry global colour table is declared once and reused by every frame,
    so no per-frame palette is emitted. Each frame's image data is a single
    short sub-block, which is all a structural frame walk needs to count it.
    """
    assert frame_count >= 1, "a GIF carries at least one frame"
    # Packed logical-screen-descriptor byte: global colour table present with a
    # two-entry table (size field 0), no colour-resolution or sort flags.
    logical_screen = (
        GIF_HEADER
        + struct.pack("<HH", width, height)
        + bytes([_GLOBAL_COLOUR_TABLE_FLAG, 0, 0])
        + b"\x00\x00\x00"  # entry 0: black
        + b"\xff\x00\x00"  # entry 1: red
    )
    frame = (
        b"\x2c"  # image descriptor separator
        + struct.pack("<HHHH", 0, 0, width, height)  # left, top, width, height
        + b"\x00"  # packed: no local colour table, not interlaced
        + bytes([_LZW_MIN_CODE_SIZE])
        + b"\x02\x4c\x01"  # one data sub-block: length 2, two payload bytes
        + b"\x00"  # sub-block terminator
    )
    return logical_screen + frame * frame_count + b"\x3b"
