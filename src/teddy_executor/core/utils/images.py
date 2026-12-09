"""Pure helpers for naming and transporting local raster image attachments."""

from __future__ import annotations

import base64

from teddy_executor.core.domain.models.project_context import ImageAttachment

_BYTES_PER_KILOBYTE = 1024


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


def to_data_url(media_type: str, data: bytes) -> str:
    """Encode raw image bytes as a ``data:`` URL carrying ``media_type``."""
    encoded = base64.b64encode(data).decode("ascii")
    return f"data:{media_type};base64,{encoded}"
