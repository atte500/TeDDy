"""Pure helpers that name, measure, and identify a local raster image."""

from __future__ import annotations

import hashlib
import struct

import pytest

from teddy_executor.core.domain.models.exceptions import ImageFormatError
from teddy_executor.core.utils.images import (
    build_image_attachment,
    digest_from_data_url,
    image_digest,
    is_image_source,
    parse_dimensions,
    sniff_media_type,
    to_data_url,
)
from tests.harness.setup.png_fixture import build_minimal_png


def _jpeg_bytes(width: int, height: int) -> bytes:
    """Return a minimal JPEG carrying a parseable SOF0 frame header."""
    app0_data = b"JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    app0 = b"\xff\xe0" + struct.pack(">H", len(app0_data) + 2) + app0_data
    sof = (
        b"\xff\xc0"
        + struct.pack(">H", 11)
        + b"\x08"
        + struct.pack(">HH", height, width)
        + b"\x01\x01\x11\x00"
    )
    return b"\xff\xd8" + app0 + sof + b"\xff\xd9"


def _gif_bytes(width: int, height: int) -> bytes:
    """Return a minimal GIF header declaring the requested logical size."""
    return b"GIF89a" + struct.pack("<HH", width, height) + b"\x00\x00\x00"


def _riff(fourcc: bytes, payload: bytes) -> bytes:
    """Wrap ``payload`` in a minimal RIFF/WEBP container for ``fourcc``."""
    chunk = fourcc + struct.pack("<I", len(payload)) + payload
    body = b"WEBP" + chunk
    return b"RIFF" + struct.pack("<I", len(body)) + body


def _webp_vp8x_bytes(width: int, height: int) -> bytes:
    payload = (
        b"\x00\x00\x00\x00"
        + (width - 1).to_bytes(3, "little")
        + (height - 1).to_bytes(3, "little")
    )
    return _riff(b"VP8X", payload)


def _webp_vp8_bytes(width: int, height: int) -> bytes:
    payload = b"\x00\x00\x00" + b"\x9d\x01\x2a" + struct.pack("<HH", width, height)
    return _riff(b"VP8 ", payload)


def _webp_vp8l_bytes(width: int, height: int) -> bytes:
    packed = (width - 1) | ((height - 1) << 14)
    payload = b"\x2f" + packed.to_bytes(4, "little")
    return _riff(b"VP8L", payload)


@pytest.mark.parametrize(
    "source",
    ["a.png", "a.PNG", "b.jpg", "b.JPEG", "c.webp", "d.gif", "dir/e.png", "a.png?x=1"],
)
def test_is_image_source_accepts_the_supported_set(source: str) -> None:
    assert is_image_source(source) is True


@pytest.mark.parametrize(
    "source",
    ["a.svg", "a.bmp", "a.tiff", "a.heic", "a.avif", "a.txt", "a"],
)
def test_is_image_source_rejects_other_sources(source: str) -> None:
    assert is_image_source(source) is False


@pytest.mark.parametrize(
    "data,media_type",
    [
        (build_minimal_png(), "image/png"),
        (_jpeg_bytes(4, 3), "image/jpeg"),
        (_gif_bytes(4, 3), "image/gif"),
        (_webp_vp8x_bytes(4, 3), "image/webp"),
        (_webp_vp8_bytes(4, 3), "image/webp"),
        (_webp_vp8l_bytes(4, 3), "image/webp"),
    ],
)
def test_sniff_media_type_reads_the_magic_bytes(data: bytes, media_type: str) -> None:
    assert sniff_media_type(data) == media_type


def test_sniff_media_type_rejects_unknown_bytes() -> None:
    with pytest.raises(ImageFormatError):
        sniff_media_type(b"not an image")


@pytest.mark.parametrize(
    "data,width,height",
    [
        (build_minimal_png(width=4, height=3), 4, 3),
        (_jpeg_bytes(width=8, height=6), 8, 6),
        (_gif_bytes(width=12, height=9), 12, 9),
        (_webp_vp8x_bytes(width=640, height=480), 640, 480),
        (_webp_vp8_bytes(width=320, height=200), 320, 200),
        (_webp_vp8l_bytes(width=100, height=50), 100, 50),
    ],
)
def test_parse_dimensions_reads_the_true_size(
    data: bytes, width: int, height: int
) -> None:
    assert parse_dimensions(data) == (width, height)


def test_parse_dimensions_rejects_unknown_bytes() -> None:
    with pytest.raises(ImageFormatError):
        parse_dimensions(b"nope")


def test_build_image_attachment_names_the_payload() -> None:
    png = build_minimal_png(width=4, height=3)
    attachment = build_image_attachment("artifacts/shop.png", png)

    assert attachment.path == "artifacts/shop.png"
    assert attachment.media_type == "image/png"
    assert (attachment.width, attachment.height) == (4, 3)
    assert attachment.byte_size == len(png)
    assert attachment.digest == "sha256:" + hashlib.sha256(png).hexdigest()


def test_mislabelled_extension_yields_the_sniffed_media_type() -> None:
    jpeg = _jpeg_bytes(width=5, height=5)
    attachment = build_image_attachment("artifacts/mislabelled.png", jpeg)

    assert attachment.media_type == "image/jpeg"
    assert (attachment.width, attachment.height) == (5, 5)


def test_image_digest_is_the_canonical_sha256_identity() -> None:
    payload = build_minimal_png()

    assert image_digest(payload) == "sha256:" + hashlib.sha256(payload).hexdigest()


def test_digest_from_data_url_round_trips_the_encoded_bytes() -> None:
    payload = build_minimal_png(width=4, height=3)

    assert digest_from_data_url(to_data_url("image/png", payload)) == image_digest(
        payload
    )


def test_digest_from_data_url_rejects_a_remote_url() -> None:
    assert digest_from_data_url("https://example.com/a.png") is None
