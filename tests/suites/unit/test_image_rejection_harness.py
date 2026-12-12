"""Harness coverage: the image-rejection probe double and the no-image assertion.

The Adapter and Wiring deliverables need a provider that behaves like
OpenRouter's routing refusal: the exact 404 payload while a request carries an
image part, and a normal completion once the image is gone. They also need a
helper that asserts a confirmation request carries no ``image_url`` part. These
tests pin both doubles so a later drive through the real adapter rests on a
faithful stand-in.
"""

from __future__ import annotations

import pytest

from tests.harness.setup.content_parts import assert_no_image_parts
from tests.harness.setup.litellm_doubles import (
    ImageRejectingLitellmProvider,
    NotFoundError,
)

MODEL = "openrouter/deepseek/deepseek-chat-v3.1"
DATA_URL = "data:image/png;base64,iVBORw0KGgo="


def _image_messages() -> list[dict]:
    return [
        {"role": "system", "content": "sys"},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "describe this"},
                {"type": "image_url", "image_url": {"url": DATA_URL}},
            ],
        },
    ]


def _text_messages() -> list[dict]:
    return [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "just text"},
    ]


def test_provider_rejects_an_image_request_with_openrouters_404():
    provider = ImageRejectingLitellmProvider()

    with pytest.raises(NotFoundError) as excinfo:
        provider.completion(messages=_image_messages(), model=MODEL)

    error = excinfo.value
    assert type(error).__name__ == "NotFoundError"
    assert error.status_code == 404
    assert "support image input" in str(error)


def test_provider_succeeds_once_the_image_is_gone():
    provider = ImageRejectingLitellmProvider(completion_content="# Mock Plan")

    response = provider.completion(messages=_text_messages(), model=MODEL)

    assert response.choices[0].message.content == "# Mock Plan"


def test_provider_records_every_completion():
    provider = ImageRejectingLitellmProvider()

    with pytest.raises(NotFoundError):
        provider.completion(messages=_image_messages(), model=MODEL)
    provider.completion(messages=_text_messages(), model=MODEL)

    assert len(provider.completion_calls) == 2


def test_provider_answers_preflight():
    provider = ImageRejectingLitellmProvider()

    assert provider.validate_environment(model=MODEL) == {"missing_keys": []}
    assert provider.get_llm_provider(model=MODEL)


def test_no_image_part_helper_passes_on_a_text_only_request():
    assert_no_image_parts(_text_messages())


def test_no_image_part_helper_passes_on_a_stripped_list():
    messages = [
        {
            "role": "user",
            "content": [{"type": "text", "text": "describe this"}],
        }
    ]

    assert_no_image_parts(messages)


def test_no_image_part_helper_fails_when_an_image_part_remains():
    with pytest.raises(AssertionError):
        assert_no_image_parts(_image_messages())
