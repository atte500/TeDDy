"""Contract tests: a permanent image failure becomes an ImageRejectionCandidateError.

The adapter cannot read a provider's prose to name an image rejection: a
provider may refuse for many reasons and the wording is not trustworthy. So a
request that carried an image part and then failed permanently for a non-auth
reason raises ``ImageRejectionCandidateError`` naming the model, the digests the
request carried, and the original error. The core strips those digests and
retries once, recording them only if the retry clears the failure. A transient
fault is retried by the budget loop and an auth failure is a configuration
error, so neither ever becomes a candidate.

The adapter is driven through its ``_litellm_provider`` constructor seam with a
hand-written scripted provider, so no global patching is involved.
"""

from __future__ import annotations

import hashlib
from typing import Any

import pytest

from teddy_executor.adapters.outbound.litellm_adapter import LiteLLMAdapter
from teddy_executor.core.domain.models.exceptions import (
    ConfigurationError,
    ImageRejectionCandidateError,
)
from teddy_executor.core.ports.outbound.llm_client import LlmApiError
from teddy_executor.core.utils.images import to_data_url
from tests.harness.setup.png_fixture import build_minimal_png

MODEL = "vision-less-model"
IMAGE_PATH = "artifacts/shop-open.png"


class _ProviderError(Exception):
    """A provider failure carrying the HTTP status code the adapter classifies."""

    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message)
        self.status_code = status_code


class _ScriptedCompletionProvider:
    """A litellm seam that answers preflight and raises scripted failures."""

    def __init__(self, *errors: Exception) -> None:
        self._errors = list(errors)
        self.completion_calls: list[dict[str, Any]] = []

    def validate_environment(self, model: str) -> dict[str, Any]:
        return {"missing_keys": []}

    def get_llm_provider(self, model: str) -> Any:
        return ("openai", model, None, None)

    def completion(self, **kwargs: Any) -> Any:
        self.completion_calls.append(kwargs)
        index = min(len(self.completion_calls) - 1, len(self._errors) - 1)
        raise self._errors[index]


def _digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _adapter(mock_config, provider, **kwargs) -> LiteLLMAdapter:
    settings = {
        "llm.model": MODEL,
        "llm.api_key": "sk-test",  # pragma: allowlist secret
    }
    mock_config.get_setting.side_effect = lambda key, default=None: settings.get(
        key, default
    )
    return LiteLLMAdapter(
        config_service=mock_config, _litellm_provider=provider, **kwargs
    )


def _image_messages(*payloads: bytes) -> list[dict]:
    content: list[dict] = [{"type": "text", "text": f"[{IMAGE_PATH}]"}]
    for payload in payloads:
        content.append(
            {
                "type": "image_url",
                "image_url": {"url": to_data_url("image/png", payload)},
            }
        )
    return [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": content},
    ]


def _text_messages() -> list[dict]:
    return [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "just text"},
    ]


def test_a_permanent_image_failure_raises_the_candidate(mock_config):
    png = build_minimal_png(width=4, height=3)
    error = _ProviderError("Invalid content type: no image support.", 400)
    adapter = _adapter(mock_config, _ScriptedCompletionProvider(error))

    with pytest.raises(ImageRejectionCandidateError) as excinfo:
        adapter.get_completion(_image_messages(png), model=MODEL)

    candidate = excinfo.value
    assert candidate.model == MODEL
    assert candidate.cause is error
    assert candidate.digests == (_digest(png),)


def test_every_image_digest_present_in_the_failed_request_is_named(mock_config):
    first = build_minimal_png(width=4, height=3)
    second = build_minimal_png(width=5, height=2)
    error = _ProviderError("No endpoints found that support image input", 404)
    adapter = _adapter(mock_config, _ScriptedCompletionProvider(error))

    with pytest.raises(ImageRejectionCandidateError) as excinfo:
        adapter.get_completion(_image_messages(first, second), model=MODEL)

    assert set(excinfo.value.digests) == {_digest(first), _digest(second)}


def test_the_candidate_is_not_raised_without_an_image_part(mock_config):
    error = _ProviderError("Invalid value for 'temperature': must be <= 2", 400)
    adapter = _adapter(mock_config, _ScriptedCompletionProvider(error))

    with pytest.raises(LlmApiError):
        adapter.get_completion(_text_messages(), model=MODEL)


def test_an_auth_failure_with_an_image_raises_a_configuration_error(mock_config):
    png = build_minimal_png()
    error = _ProviderError("Incorrect API key provided", 401)
    adapter = _adapter(mock_config, _ScriptedCompletionProvider(error))

    with pytest.raises(ConfigurationError):
        adapter.get_completion(_image_messages(png), model=MODEL)


def test_a_transient_image_failure_is_retried_not_candidated(
    mock_config, mock_time_service
):
    png = build_minimal_png()
    provider = _ScriptedCompletionProvider(_ProviderError("Service Unavailable", 503))
    ticks = iter([0.0, 100.0, 200.0])
    adapter = _adapter(
        mock_config,
        provider,
        time_service=mock_time_service,
        monotonic=lambda: next(ticks),
    )

    with pytest.raises(LlmApiError):
        adapter.get_completion(_image_messages(png), model=MODEL)

    assert len(provider.completion_calls) == 2
