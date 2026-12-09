"""Gate test for the deterministic PNG builder in the test harness.

Proves the constructed bytes are a structurally valid PNG whose declared
dimensions and pixel payload survive a stdlib decode, mirroring the PDF
fixture's gate test. No third-party imaging library is required: the builder
hand-writes the signature, IHDR, IDAT, and IEND chunks with computed CRCs.
"""

from __future__ import annotations

import struct
import zlib

import pytest

from tests.harness.setup.png_fixture import build_minimal_png

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _read_chunks(data: bytes) -> list[tuple[bytes, bytes, int]]:
    assert data.startswith(PNG_SIGNATURE), "missing PNG signature"
    chunks: list[tuple[bytes, bytes, int]] = []
    pos = len(PNG_SIGNATURE)
    while pos < len(data):
        (length,) = struct.unpack(">I", data[pos : pos + 4])
        tag = data[pos + 4 : pos + 8]
        payload = data[pos + 8 : pos + 8 + length]
        (crc,) = struct.unpack(">I", data[pos + 8 + length : pos + 12 + length])
        chunks.append((tag, payload, crc))
        pos += 12 + length
    return chunks


@pytest.mark.parametrize("width,height", [(1, 1), (4, 3), (16, 9)])
def test_built_png_declares_the_requested_dimensions(width: int, height: int) -> None:
    chunks = _read_chunks(build_minimal_png(width=width, height=height))
    ihdr = next(payload for tag, payload, _ in chunks if tag == b"IHDR")
    declared_width, declared_height, bit_depth, color_type = struct.unpack(
        ">IIBB", ihdr[:10]
    )
    assert (declared_width, declared_height) == (width, height)
    assert bit_depth == 8
    assert color_type == 2  # truecolour RGB


def test_built_png_idat_decompresses_to_the_declared_scanlines() -> None:
    width, height = 4, 3
    chunks = _read_chunks(build_minimal_png(width=width, height=height))
    idat = b"".join(payload for tag, payload, _ in chunks if tag == b"IDAT")
    raw = zlib.decompress(idat)
    stride = 1 + width * 3
    assert len(raw) == height * stride
    for row in range(height):
        assert raw[row * stride] == 0  # scanline filter byte: None


def test_every_chunk_crc_matches_its_tag_and_payload() -> None:
    for tag, payload, crc in _read_chunks(build_minimal_png()):
        assert crc == (zlib.crc32(tag + payload) & 0xFFFFFFFF), (
            f"CRC mismatch in {tag!r} chunk"
        )


def test_builder_output_ends_with_the_iend_chunk() -> None:
    assert build_minimal_png().endswith(b"\x00\x00\x00\x00IEND\xaeB`\x82")
