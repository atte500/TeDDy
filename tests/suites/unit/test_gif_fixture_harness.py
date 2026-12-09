"""Gate test for the deterministic GIF builder in the test harness.

Proves ``build_gif`` emits a structurally valid GIF: the signature, a logical
screen descriptor stating the requested dimensions, exactly one image
descriptor per requested frame (each with its colour table and data sub-blocks
skipped by length), and a trailer. Mirrors the PNG fixture gate test; no
imaging library is required because the bytes are walked by a stdlib reader.
"""

from __future__ import annotations

import struct

import pytest

from tests.harness.setup.gif_fixture import build_gif

GIF_SIGNATURES = (b"GIF87a", b"GIF89a")


def _skip_sub_blocks(data: bytes, pos: int) -> int:
    while True:
        size = data[pos]
        pos += 1
        if size == 0:
            return pos
        pos += size


def _count_image_descriptors(data: bytes) -> int:
    assert data[:6] in GIF_SIGNATURES, "missing GIF signature"
    packed = data[10]
    pos = 13
    if packed & 0x80:  # global colour table present
        pos += 3 * (2 ** ((packed & 0x07) + 1))
    frames = 0
    while pos < len(data):
        block = data[pos]
        if block == 0x3B:  # trailer
            break
        if block == 0x2C:  # image descriptor
            frames += 1
            local_packed = data[pos + 9]
            pos += 10
            if local_packed & 0x80:  # local colour table present
                pos += 3 * (2 ** ((local_packed & 0x07) + 1))
            pos += 1  # LZW minimum code size
            pos = _skip_sub_blocks(data, pos)
        elif block == 0x21:  # extension introducer
            pos += 2  # introducer + label
            pos = _skip_sub_blocks(data, pos)
        else:
            raise AssertionError(f"unexpected GIF block 0x{block:02x} at {pos}")
    return frames


@pytest.mark.parametrize("frame_count", [1, 2, 3, 5])
def test_builder_emits_one_image_descriptor_per_frame(frame_count: int) -> None:
    assert _count_image_descriptors(build_gif(frame_count=frame_count)) == frame_count


def test_builder_starts_with_a_signature_and_ends_with_a_trailer() -> None:
    data = build_gif(frame_count=2)
    assert data[:6] in GIF_SIGNATURES
    assert data[-1] == 0x3B


def test_builder_declares_the_requested_screen_dimensions() -> None:
    data = build_gif(frame_count=1, width=7, height=5)
    width, height = struct.unpack("<HH", data[6:10])
    assert (width, height) == (7, 5)
