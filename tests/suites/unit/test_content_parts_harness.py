"""Gate test for the content-part assertion helper in the test harness.

Proves the helper reads the ordered content parts recorded by the real
``FakeLlmClient`` and states an interleaved shape by content, not by part type
alone, so an image-transport assertion cannot pass on a mis-ordered list.
"""

from __future__ import annotations

import base64

import pytest

from tests.harness.setup.content_parts import (
    ImagePart,
    TextPart,
    assert_content_parts,
)
from tests.harness.setup.fake_llm_client import FakeLlmClient
from tests.harness.setup.png_fixture import build_minimal_png

PREFIX = "Turn context follows."
LABEL = "[artifacts/shop-open.png]"


def _record(messages: list[dict]) -> list[dict]:
    fake = FakeLlmClient()
    fake.get_completion(messages)
    return fake.completion_calls[0]["messages"]


def _image_message(png: bytes) -> list[dict]:
    data_url = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
    return [
        {"role": "system", "content": "sys"},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": PREFIX},
                {"type": "text", "text": LABEL},
                {"type": "image_url", "image_url": {"url": data_url}},
            ],
        },
    ]


def test_helper_accepts_prefix_label_and_image_in_order() -> None:
    png = build_minimal_png()
    recorded = _record(_image_message(png))

    assert_content_parts(
        recorded,
        [
            TextPart(PREFIX),
            TextPart(LABEL),
            ImagePart(media_type="image/png", data=png),
        ],
    )


def test_helper_rejects_a_swapped_prefix_and_label() -> None:
    png = build_minimal_png()
    recorded = _record(_image_message(png))

    with pytest.raises(AssertionError):
        assert_content_parts(
            recorded,
            [
                TextPart(LABEL),
                TextPart(PREFIX),
                ImagePart(media_type="image/png", data=png),
            ],
        )


def test_helper_rejects_a_mismatched_media_type() -> None:
    png = build_minimal_png()
    recorded = _record(_image_message(png))

    with pytest.raises(AssertionError):
        assert_content_parts(
            recorded,
            [
                TextPart(PREFIX),
                TextPart(LABEL),
                ImagePart(media_type="image/jpeg", data=png),
            ],
        )


def test_helper_rejects_a_wrong_part_count() -> None:
    png = build_minimal_png()
    recorded = _record(_image_message(png))

    with pytest.raises(AssertionError):
        assert_content_parts(recorded, [TextPart(PREFIX)])
