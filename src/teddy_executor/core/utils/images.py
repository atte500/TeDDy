"""Pure helpers for naming and transporting local raster image attachments."""

from __future__ import annotations

import base64
import hashlib
import struct

from teddy_executor.core.domain.models.exceptions import ImageFormatError
from teddy_executor.core.domain.models.project_context import ImageAttachment

_BYTES_PER_KILOBYTE = 1024
_IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp", ".gif")
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_JPEG_SIGNATURE = b"\xff\xd8\xff"
_GIF_SIGNATURES = (b"GIF87a", b"GIF89a")

_JPEG_MARKER = 0xFF
_JPEG_START_OF_IMAGE = 0xD8
_JPEG_END_OF_IMAGE = 0xD9
_JPEG_RESTART_MIN = 0xD0
_JPEG_RESTART_MAX = 0xD7
_JPEG_SOF_MARKERS = (
    0xC0,
    0xC1,
    0xC2,
    0xC3,
    0xC5,
    0xC6,
    0xC7,
    0xC9,
    0xCA,
    0xCB,
    0xCD,
    0xCE,
    0xCF,
)


def _human_size(byte_size: int) -> str:
    """Render a byte count as a compact human-readable size."""
    if byte_size < _BYTES_PER_KILOBYTE:
        return f"{byte_size} B"
    return f"{round(byte_size / _BYTES_PER_KILOBYTE)} KB"


def image_reference_line(attachment: ImageAttachment) -> str:
    """Render the one-line reference naming an attachment's format and identity.

    The same line is the action's own output, the next turn's contents entry,
    and the label placed directly before the image part in the request, so an
    agent can tie the bytes it receives to the file it named.
    """
    return (
        f"--- IMAGE: {attachment.media_type} \u00b7 "
        f"{attachment.width}x{attachment.height} \u00b7 "
        f"{_human_size(attachment.byte_size)} \u00b7 {attachment.digest} ---"
    )


def image_request_label(attachment: ImageAttachment) -> str:
    """Render the label placed directly before an attachment's bytes.

    The label names the file the bytes came from, then repeats the reference
    line, so the model can tie the part to both the path it read and the
    digest that identifies the payload.
    """
    return f"{attachment.path}\n{image_reference_line(attachment)}"


def image_unsupported_line(model: str) -> str:
    """Render the degraded entry stating the model cannot inspect images.

    A provider that rejected the image part degrades the turn instead of ending
    the session: the entry keeps a one-line shape like the reference line it
    replaces, and names the model that refused so a later switch to a
    vision-capable model is a different, re-evaluated answer.
    """
    return f"--- IMAGE NOT SHOWN: model '{model}' cannot inspect images ---"


def to_data_url(media_type: str, data: bytes) -> str:
    """Encode raw image bytes as a ``data:`` URL carrying ``media_type``."""
    encoded = base64.b64encode(data).decode("ascii")
    return f"data:{media_type};base64,{encoded}"


def is_image_source(source: str) -> bool:
    """Return True when the path names a raster image in the accepted set.

    Matching is case-insensitive and ignores a query string or fragment, so a
    signed URL such as ``shot.png?token=...`` still counts. SVG is excluded: it
    is XML text and its markup is rendered verbatim instead of as a raster box.
    """
    without_query = source.split("?", 1)[0].split("#", 1)[0].lower()
    return without_query.endswith(_IMAGE_SUFFIXES)


def sniff_media_type(data: bytes) -> str:
    """Return the media type the payload's magic bytes declare.

    The bytes are the authority, not the file name, so a ``.png`` holding JPEG
    data reports ``image/jpeg`` — the provider validates bytes, not names.
    """
    if data.startswith(_PNG_SIGNATURE):
        return "image/png"
    if data.startswith(_JPEG_SIGNATURE):
        return "image/jpeg"
    if data[:6] in _GIF_SIGNATURES:
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    raise ImageFormatError("Payload is not a recognized image format")


def parse_dimensions(data: bytes) -> tuple[int, int]:
    """Return the pixel ``(width, height)`` the payload declares."""
    media_type = sniff_media_type(data)
    if media_type == "image/png":
        width, height = struct.unpack(">II", data[16:24])
        return width, height
    if media_type == "image/jpeg":
        return _jpeg_dimensions(data)
    if media_type == "image/gif":
        width, height = struct.unpack("<HH", data[6:10])
        return width, height
    return _webp_dimensions(data)


def build_image_attachment(path: str, data: bytes) -> ImageAttachment:
    """Assemble the reference metadata for an image payload read from ``path``."""
    width, height = parse_dimensions(data)
    return ImageAttachment(
        path=path,
        media_type=sniff_media_type(data),
        width=width,
        height=height,
        byte_size=len(data),
        digest="sha256:" + hashlib.sha256(data).hexdigest(),
    )


def _jpeg_dimensions(data: bytes) -> tuple[int, int]:
    """Scan JPEG segments for the frame header that states the frame size."""
    index = 2
    while index + 8 < len(data):
        if data[index] != _JPEG_MARKER:
            index += 1
            continue
        marker = data[index + 1]
        if marker in _JPEG_SOF_MARKERS:
            height, width = struct.unpack(">HH", data[index + 5 : index + 9])
            return width, height
        if marker == _JPEG_END_OF_IMAGE:
            break
        if (
            marker == _JPEG_START_OF_IMAGE
            or _JPEG_RESTART_MIN <= marker <= _JPEG_RESTART_MAX
        ):
            index += 2
            continue
        segment_length = struct.unpack(">H", data[index + 2 : index + 4])[0]
        index += 2 + segment_length
    raise ImageFormatError("JPEG payload carries no frame header")


def _webp_dimensions(data: bytes) -> tuple[int, int]:
    """Read the frame size from a WebP RIFF container's variant chunk."""
    fourcc = data[12:16]
    body = data[20:]
    if fourcc == b"VP8X":
        return (
            int.from_bytes(body[4:7], "little") + 1,
            int.from_bytes(body[7:10], "little") + 1,
        )
    if fourcc == b"VP8 ":
        return (
            int.from_bytes(body[6:8], "little"),
            int.from_bytes(body[8:10], "little"),
        )
    if fourcc == b"VP8L":
        packed = int.from_bytes(body[1:5], "little")
        return (packed & 0x3FFF) + 1, ((packed >> 14) & 0x3FFF) + 1
    raise ImageFormatError(f"Unsupported WebP chunk {fourcc!r}")
