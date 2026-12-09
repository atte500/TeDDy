from abc import ABC, abstractmethod
from typing import Any, Dict, List, Mapping, Optional, Union

from teddy_executor.core.domain.models.token_usage import TokenUsage

# A message body is either a plain string or an ordered list of content parts
# (text, image_url). The union keeps every text caller valid while letting an
# image part travel directly after the label that names it.
MessageContent = Union[str, List[Dict[str, Any]]]


class LlmApiError(Exception):
    """Raised for any failures during an LLM API call."""

    pass


class ILlmClient(ABC):
    """
    Generic interface for communicating with a Large Language Model.
    """

    @abstractmethod
    def get_completion(
        self,
        messages: List[Dict[str, Any]],
        model: Optional[str] = None,
        llm_overrides: Optional[Mapping[str, Any]] = None,
        **kwargs: Any,
    ) -> Any:
        """
        Sends a request to an LLM and returns the completed response object.

        Args:
            messages: A list of message dictionaries (role/content), where each
                ``content`` is either a plain string or an ordered list of content
                parts (``text``, ``image_url``) so an image travels directly after
                the label naming it.
            model: Optional identifier for the target model (overrides config).
            llm_overrides: Optional per-persona overlay merged over the global
                ``llm`` block, with ``model`` still applied last.
            **kwargs: Additional parameters for the LLM provider.

        Returns:
            The provider completion object.

        Raises:
            LlmApiError: For any failures during the API call.
        """
        pass

    @abstractmethod
    def get_token_count(
        self, messages: List[Dict[str, Any]], model: Optional[str] = None
    ) -> int:
        """
        Calculates the number of tokens in the payload.
        """
        pass

    def get_text_token_count(self, text: str, model: Optional[str] = None) -> int:
        """
        Calculates the number of tokens for a raw string.
        """
        raise NotImplementedError(
            "ILlmClient implementation must provide get_text_token_count"
        )

    def get_token_usage(self, completion_response: Any) -> TokenUsage:
        """
        Returns the provider-reported token usage for a completion response.

        A client that cannot observe usage inherits this default, which
        reports zeros so an unknown count is never rendered as a cache
        estimate.
        """
        return TokenUsage()

    @abstractmethod
    def get_completion_cost(
        self, completion_response: Any, model_override: Optional[str] = None
    ) -> float:
        """
        Calculates the precise USD cost of a completion response.
        """
        pass

    @abstractmethod
    def validate_config(self, include_remote: bool = False) -> List[str]:
        """
        Validates the current configuration (API keys, models, etc.).
        If include_remote is True, performs a lightweight connectivity check.

        Returns:
            A list of error messages. An empty list indicates valid configuration.
        """
        pass

    @abstractmethod
    def get_context_window(self, model: Optional[str] = None) -> int:
        """
        Returns the maximum context window size (tokens) for the specified model.
        Returns 0 if the limit is unknown.
        """
        pass

    @abstractmethod
    def supports_pricing(self, model: Optional[str] = None) -> bool:
        """
        Returns True if the model has known pricing metadata (even if $0.00).
        Returns False if pricing info is missing from the registry.
        """
        pass
