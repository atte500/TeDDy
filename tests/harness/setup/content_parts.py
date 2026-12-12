"""Content-part assertions for recorded LLM messages in the test harness.

``FakeLlmClient`` records the exact ``messages`` list it was handed, so an
image-transport assertion can read that value directly. The helper folds each
expected part into a typed descriptor and compares ordered content, because a
label naming an image is itself a ``text`` part and the part type alone cannot
tell a prefix from a label.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import Any, Dict, List, Sequence, Union


@dataclass(frozen=True)
class TextPart:
    """An expected ``text`` content part carrying exactly ``text``."""

    text: str


@dataclass(frozen=True)
class ImagePart:
    """An expected ``image_url`` content part carrying ``data`` as ``media_type``."""

    media_type: str
    data: bytes

    def data_url(self) -> str:
        """Return the ``data:`` URL the part's ``image_url`` payload must carry."""
        encoded = base64.b64encode(self.data).decode("ascii")
        return f"data:{self.media_type};base64,{encoded}"


ExpectedPart = Union[TextPart, ImagePart]


def _last_user_content(messages: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Return the content list of the last user message, asserting it is a list."""
    user = next((m for m in reversed(messages) if m.get("role") == "user"), None)
    assert user is not None, "expected a user message in the recorded request"
    content = user.get("content")
    assert isinstance(content, list), (
        "expected the user content to be an ordered list of parts, "
        f"got {type(content).__name__}"
    )
    return content


def assert_content_parts(
    messages: Sequence[Dict[str, Any]], expected: Sequence[ExpectedPart]
) -> None:
    """Assert the last user message's content list matches ``expected`` by order.

    Each descriptor is compared by content, not by part type alone, so a swapped
    prefix and label or a mismatched media type fails loudly rather than passing
    on an interchangeable pair of ``text``/``image_url`` parts.
    """
    content = _last_user_content(messages)

    assert len(content) == len(expected), (
        f"expected {len(expected)} content parts, got {len(content)}: "
        f"{[part.get('type') for part in content]}"
    )

    for index, (part, want) in enumerate(zip(content, expected)):
        if isinstance(want, TextPart):
            assert part.get("type") == "text", (
                f"part {index}: expected a text part, got {part.get('type')!r}"
            )
            assert part.get("text") == want.text, (
                f"part {index}: expected text {want.text!r}, got {part.get('text')!r}"
            )
        else:
            assert part.get("type") == "image_url", (
                f"part {index}: expected an image_url part, got {part.get('type')!r}"
            )
            image = part.get("image_url") or {}
            assert image.get("url") == want.data_url(), (
                f"part {index}: image data URL mismatch "
                f"(expected {want.media_type} carrying {len(want.data)} bytes)"
            )


def assert_no_image_parts(messages: Sequence[Dict[str, Any]]) -> None:
    """Assert the last user message carries no ``image_url`` content part.

    A degraded, text-only request carries the payload as a plain string, which
    trivially has no image part. A list-shaped request is walked so a leftover
    image part fails loudly, proving a confirmation actually stripped it.
    """
    user = next((m for m in reversed(messages) if m.get("role") == "user"), None)
    assert user is not None, "expected a user message in the recorded request"
    content = user.get("content")
    if isinstance(content, str):
        return
    assert isinstance(content, list), (
        "expected the user content to be a string or an ordered list of parts, "
        f"got {type(content).__name__}"
    )
    image_parts = [part for part in content if part.get("type") == "image_url"]
    assert not image_parts, (
        f"expected no image_url part, found {len(image_parts)}: {image_parts}"
    )
