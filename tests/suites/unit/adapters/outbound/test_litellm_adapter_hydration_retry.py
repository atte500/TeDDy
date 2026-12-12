"""Contract tests: a failed hydration re-issue is translated, never raw.

A not-found error on a request without an image triggers one metadata-hydration
re-issue. That re-issue runs inside the adapter's own error handler, so an
unwrapped second failure would escape as a raw library exception and defeat the
loop's translation. The re-issue is wrapped so its failure routes through the
adapter's translation and surfaces as a domain error instead.
"""

from __future__ import annotations

from typing import Any

import pytest

from teddy_executor.adapters.outbound.litellm_adapter import LiteLLMAdapter
from teddy_executor.core.ports.outbound.llm_client import LlmApiError

MODEL = "openrouter/some-alias"


class NotFoundError(Exception):
    """Mirrors litellm's ``NotFoundError`` so the type-name check matches."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.status_code = 404


class _HydrationProvider:
    """Raises a not-found on the first call, then the scripted retry error."""

    NotFoundError = NotFoundError

    def __init__(self, retry_error: Exception) -> None:
        self._retry_error = retry_error
        self.model_cost: dict[str, Any] = {}
        self.completion_calls: list[dict[str, Any]] = []

    def validate_environment(self, model: str) -> dict[str, Any]:
        return {"missing_keys": []}

    def get_llm_provider(self, model: str) -> Any:
        return ("openrouter", model, None, None)

    def completion(self, **kwargs: Any) -> Any:
        self.completion_calls.append(kwargs)
        if len(self.completion_calls) == 1:
            raise NotFoundError("This model isn't mapped yet. model=some-alias")
        raise self._retry_error


class _Hydrator:
    """Returns metadata for any model so the re-issue runs."""

    def get_metadata(self, model_id: str) -> dict[str, Any]:
        return {"context_window": 1000, "pricing": {}}


def _adapter(mock_config, provider, hydrator) -> LiteLLMAdapter:
    settings = {
        "llm.model": MODEL,
        "llm.api_key": "sk-test",  # pragma: allowlist secret
    }
    mock_config.get_setting.side_effect = lambda key, default=None: settings.get(
        key, default
    )
    return LiteLLMAdapter(
        config_service=mock_config,
        hydrator=hydrator,
        _litellm_provider=provider,
    )


def _text_messages() -> list[dict]:
    return [{"role": "user", "content": "just text"}]


def test_a_failed_hydration_re_issue_is_translated(mock_config):
    retry_error = NotFoundError("still not mapped")
    provider = _HydrationProvider(retry_error)
    adapter = _adapter(mock_config, provider, _Hydrator())

    with pytest.raises(LlmApiError) as excinfo:
        adapter.get_completion(_text_messages(), model=MODEL)

    assert excinfo.value.__cause__ is retry_error
    assert len(provider.completion_calls) == 2
