"""Contract tests: a provider image rejection becomes ImageInputUnsupportedError.

A text-only model that refuses an image part is the authority on its own
capability, so the adapter translates that refusal into
``ImageInputUnsupportedError`` naming the model, letting the core record the
refused model, degrade the entry, and retry once without bytes. Translation
fires only when the request actually carried an image part AND the message
names the refusal, so a text-only turn or a malformed non-image request keeps
its generic ``LlmApiError``.

The adapter is driven through its ``_litellm_provider`` constructor seam with a
hand-written scripted provider, so no global patching is involved.
"""

from __future__ import annotations

from typing import Any

import pytest

from teddy_executor.adapters.outbound.litellm_adapter import LiteLLMAdapter
from teddy_executor.core.domain.models.exceptions import ImageInputUnsupportedError
from teddy_executor.core.ports.outbound.llm_client import LlmApiError

MODEL = "vision-less-model"
IMAGE_PATH = "artifacts/shop-open.png"
DATA_URL = "data:image/png;base64,iVBORw0KGgo="


class _ProviderError(Exception):
    """A provider failure carrying the HTTP status code the adapter classifies."""

    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code


class _ScriptedCompletionProvider:
    """A litellm seam that answers preflight and raises one scripted failure."""

    def __init__(self, error: Exception) -> None:
        self._error = error
        self.completion_calls: list[dict[str, Any]] = []

    def validate_environment(self, model: str) -> dict[str, Any]:
        return {"missing_keys": []}

    def get_llm_provider(self, model: str) -> Any:
        return ("openai", model, None, None)

    def completion(self, **kwargs: Any) -> Any:
        self.completion_calls.append(kwargs)
        raise self._error


def _adapter(mock_config, error: Exception) -> LiteLLMAdapter:
    settings = {
        "llm.model": MODEL,
        "llm.api_key": "sk-test",  # pragma: allowlist secret
    }
    mock_config.get_setting.side_effect = lambda key, default=None: settings.get(
        key, default
    )
    return LiteLLMAdapter(
        config_service=mock_config,
        _litellm_provider=_ScriptedCompletionProvider(error),
    )


def _image_messages() -> list[dict]:
    return [
        {"role": "system", "content": "sys"},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": f"[{IMAGE_PATH}]"},
                {"type": "image_url", "image_url": {"url": DATA_URL}},
            ],
        },
    ]


def _text_messages() -> list[dict]:
    return [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "just text"},
    ]


def test_a_provider_image_rejection_becomes_image_input_unsupported(mock_config):
    error = _ProviderError(
        "Invalid content type. image_url is only supported by certain models.", 400
    )
    adapter = _adapter(mock_config, error)

    with pytest.raises(ImageInputUnsupportedError) as excinfo:
        adapter.get_completion(_image_messages(), model=MODEL)

    assert excinfo.value.model == MODEL
    assert excinfo.value.__cause__ is error


def test_the_translation_does_not_fire_without_an_image_part(mock_config):
    error = _ProviderError(
        "Invalid content type. image_url is only supported by certain models.", 400
    )
    adapter = _adapter(mock_config, error)

    with pytest.raises(LlmApiError):
        adapter.get_completion(_text_messages(), model=MODEL)


def test_an_unrelated_bad_request_with_an_image_stays_generic(mock_config):
    error = _ProviderError("Invalid value for 'temperature': must be <= 2", 400)
    adapter = _adapter(mock_config, error)

    with pytest.raises(LlmApiError):
        adapter.get_completion(_image_messages(), model=MODEL)
