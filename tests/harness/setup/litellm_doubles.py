"""Doubles for the ``litellm`` module seam.

``LiteLLMAdapter`` reaches the library through its ``_litellm_provider``
constructor parameter, so tests inject one of these instead of patching the
global ``litellm`` module, which the architecture rules forbid.
"""

from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Sequence


class FakeLitellmProvider:
    """A minimal, scripted stand-in for the ``litellm`` module.

    It answers the two calls preflight makes and records every completion so a
    test can prove no request was issued. Reaching ``completion`` is always a
    defect in the code under test, so it fails loudly rather than returning a
    plausible response.
    """

    class AuthenticationError(Exception):
        """Mirrors the library's auth-error type for ``_is_auth_error``."""

    def __init__(self, missing_keys: Optional[List[str]] = None) -> None:
        self._missing_keys = list(missing_keys or [])
        self.completion_calls: List[Dict[str, Any]] = []

    def validate_environment(self, model: str) -> Dict[str, Any]:
        return {"missing_keys": list(self._missing_keys)}

    def get_llm_provider(self, model: str) -> Any:
        return ("openai", model, None, None)

    def completion(self, **kwargs: Any) -> Any:
        self.completion_calls.append(kwargs)
        raise AssertionError(
            "FakeLitellmProvider.completion must not be called: the "
            "configuration was rejected before any request was issued."
        )


DEFAULT_COMPLETION_CONTENT = "# Mock Plan\n\n## Action Plan\n"
DEFAULT_MODEL = "fake-model"

# OpenRouter's exact refusal for a routing alias it will not serve image input.
_OPENROUTER_IMAGE_404_MESSAGE = (
    'OpenrouterException - {"error":{"message":"No endpoints found that support '
    'image input","code":404,"metadata":{"failed_routing_step":"Filter by Image '
    'Support"}}}'
)


class NotFoundError(Exception):
    """Mirrors litellm's ``NotFoundError`` for the image-routing refusal probe.

    The adapter identifies a hydration candidate by the class name
    ``NotFoundError`` and classifies permanence by ``status_code``, so the double
    carries both: a 404 is permanent and never retried. The message reproduces
    OpenRouter's exact refusal prose.
    """

    def __init__(self, message: str, status_code: int = 404) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.body = None
        self.response = None


class ImageRejectingLitellmProvider:
    """A litellm seam that refuses an image request, then serves a text request.

    While any message carries an ``image_url`` content part, ``completion``
    raises ``NotFoundError`` carrying OpenRouter's exact 404, so a test
    reproduces the production refusal. Once the parts are gone it returns a
    well-formed response, so a strip-and-retry probe observes success. Every
    completion is recorded so a caller can assert the confirmation carried no
    image part.
    """

    NotFoundError = NotFoundError

    def __init__(self, completion_content: str = DEFAULT_COMPLETION_CONTENT) -> None:
        self._completion_content = completion_content
        self.completion_calls: List[Dict[str, Any]] = []
        self.model_cost: Dict[str, Dict[str, Any]] = {}

    def validate_environment(self, model: str) -> Dict[str, Any]:
        return {"missing_keys": []}

    def get_llm_provider(self, model: str) -> Any:
        return ("openrouter", model, None, None)

    def token_counter(self, model: str, messages: Any) -> int:
        return 0

    def completion(self, **kwargs: Any) -> Any:
        self.completion_calls.append(kwargs)
        if _request_carries_image(kwargs.get("messages")):
            raise NotFoundError(_OPENROUTER_IMAGE_404_MESSAGE)
        return _text_completion(self._completion_content, kwargs.get("model"))


def _request_carries_image(messages: Any) -> bool:
    """Return whether any message carries an ``image_url`` content part."""
    for message in messages or ():
        content = message.get("content")
        if isinstance(content, list) and any(
            isinstance(part, dict) and part.get("type") == "image_url"
            for part in content
        ):
            return True
    return False


def _text_completion(content: str, model: Any, response_cost: float = 0.0) -> Any:
    """Build a minimal, well-formed completion response for a text-only request."""
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=content), finish_reason="stop"
            )
        ],
        model=str(model or DEFAULT_MODEL),
        usage=SimpleNamespace(
            prompt_tokens=0,
            completion_tokens=0,
            prompt_tokens_details=SimpleNamespace(cached_tokens=0),
        ),
        _hidden_params={"response_cost": response_cost},
    )


class EmptyContentLitellmProvider:
    """A litellm seam that answers every completion with empty content.

    A reasoning-class model can return reasoning-only output, leaving
    ``message.content`` empty while the response itself is well formed. Every
    completion is recorded so a caller observes the requests the code under test
    actually issued, and the reported completion cost is configurable so a
    caller can assert the billed spend of a failed turn. Pricing and window
    metadata stay empty, so the adapter reads the response as authored rather
    than through a hydrated registry.
    """

    def __init__(self, response_cost: float = 0.0) -> None:
        self.completion_calls: List[Dict[str, Any]] = []
        self.model_cost: Dict[str, Dict[str, Any]] = {}
        self._response_cost = response_cost

    def validate_environment(self, model: str) -> Dict[str, Any]:
        return {"missing_keys": []}

    def get_llm_provider(self, model: str) -> Any:
        return ("openai", model, None, None)

    def token_counter(self, model: str, messages: Any) -> int:
        return 0

    def completion(self, **kwargs: Any) -> Any:
        self.completion_calls.append(kwargs)
        return _empty_completion(kwargs.get("model"), self._response_cost)


def _empty_completion(model: Any, response_cost: float = 0.0) -> Any:
    """Build a well-formed completion whose single choice carries empty content."""
    return SimpleNamespace(
        choices=[
            SimpleNamespace(message=SimpleNamespace(content=""), finish_reason="stop")
        ],
        model=str(model or DEFAULT_MODEL),
        usage=SimpleNamespace(
            prompt_tokens=0,
            completion_tokens=0,
            prompt_tokens_details=SimpleNamespace(cached_tokens=0),
        ),
        _hidden_params={"response_cost": response_cost},
    )


class ScriptedLitellmProvider:
    """A litellm seam that answers completions from a fixed script.

    Each entry pairs the completion's content with the cost the provider reports
    for it, so a caller can prove both the request sequence and each attempt's
    billed spend. The script is consumed in order and an exhausted script fails
    loudly, so an unexpected extra request surfaces as a defect instead of a
    silent repeat.
    """

    def __init__(self, script: Sequence[tuple[str, float]]) -> None:
        self._script = list(script)
        assert self._script, "ScriptedLitellmProvider requires at least one step."
        self._next = 0
        self.completion_calls: List[Dict[str, Any]] = []
        self.model_cost: Dict[str, Dict[str, Any]] = {}

    def validate_environment(self, model: str) -> Dict[str, Any]:
        return {"missing_keys": []}

    def get_llm_provider(self, model: str) -> Any:
        return ("openai", model, None, None)

    def token_counter(self, model: str, messages: Any) -> int:
        return 0

    def completion(self, **kwargs: Any) -> Any:
        self.completion_calls.append(kwargs)
        assert self._next < len(self._script), (
            "ScriptedLitellmProvider received an unexpected completion "
            f"request #{self._next + 1}."
        )
        content, response_cost = self._script[self._next]
        self._next += 1
        return _text_completion(content, kwargs.get("model"), response_cost)
