"""Unit tests: ``is_animated_gif`` distinguishes a still GIF from an animation.

A vision model silently takes frame one of an animated GIF, so execution
rejects a multi-frame payload and asks for a still rather than let an agent
believe it observed an animation. The counter walks the payload block by
block, so the frame fixture carries real colour tables and data sub-blocks.
"""

from __future__ import annotations

import pytest

from teddy_executor.core.domain.models.exceptions import ImageFormatError
from teddy_executor.core.utils.images import is_animated_gif
from tests.harness.setup.gif_fixture import build_gif


def test_a_still_gif_is_not_animated() -> None:
    assert is_animated_gif(build_gif(frame_count=1)) is False


@pytest.mark.parametrize("frame_count", [2, 3, 5])
def test_a_multi_frame_gif_is_animated(frame_count: int) -> None:
    assert is_animated_gif(build_gif(frame_count=frame_count)) is True


def test_a_non_gif_payload_raises_image_format_error() -> None:
    with pytest.raises(ImageFormatError):
        is_animated_gif(b"\x89PNG\r\n\x1a\n")
