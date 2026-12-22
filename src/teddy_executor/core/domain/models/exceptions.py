from typing import Optional, Sequence


class TeddyError(Exception):
    """Root base exception for every project domain and boundary failure."""


class PdfExtractionError(TeddyError):
    """Raised when a PDF payload cannot be parsed into its text layer."""

    def __init__(self, message: str, source: str):
        super().__init__(message)
        self.source = source


class ImageFormatError(TeddyError):
    """Raised when an image payload cannot be recognized or measured."""


class ImageRejectionCandidateError(TeddyError):
    """Raised when a provider may have rejected a request for carrying images.

    The provider's prose is not trustworthy enough to name a capability
    refusal, so the adapter raises this candidate signal instead: the caller
    strips the named image digests and retries once, recording them only if the
    retry clears the failure. ``cause`` preserves the original provider error so
    a failed confirmation can be re-raised translated rather than raw, and
    ``digests`` names every image present in the failed request.
    """

    def __init__(self, model: str, digests: Sequence[str], cause: Exception):
        super().__init__(
            f"Model '{model}' may have rejected a request carrying image input."
        )
        self.model = model
        self.digests = tuple(digests)
        self.cause = cause


class BinaryFileError(TeddyError):
    """Raised when a text read encounters non-UTF-8 binary content.

    The error names the path so the adapter reports a task-level failure
    instead of letting a raw ``UnicodeDecodeError`` escape the boundary.
    """

    def __init__(self, path: str):
        super().__init__(f"Cannot read '{path}' as text: it is binary, not UTF-8 text.")
        self.path = path


class SearchTextNotFoundError(ValueError):
    """Exception for when search text is not found during an edit operation."""

    def __init__(self, message: str, content: str):
        super().__init__(message)
        self.content = content


class FileAlreadyExistsError(FileExistsError):
    """Custom exception raised when trying to create a file that already exists."""

    def __init__(self, message: str, file_path: str):
        super().__init__(message)
        self.file_path = file_path


class MultipleMatchesFoundError(Exception):
    """Custom exception for when an edit operation finds multiple matches."""

    def __init__(self, message: str, content: str):
        super().__init__(message)
        self.content = content


class WebSearchError(Exception):
    """Custom exception raised when a web search operation fails."""

    def __init__(self, message: str, original_exception: Optional[Exception] = None):
        super().__init__(message)
        self.original_exception = original_exception


class ConfigurationError(Exception):
    """Custom exception raised when system configuration is invalid or missing."""

    def __init__(self, message: str):
        super().__init__(message)


class WebContentCacheError(TeddyError):
    """Raised when a fetched body cannot be persisted to the session cache."""

    def __init__(self, message: str, session_root: str):
        super().__init__(message)
        self.session_root = session_root


class WebContentFetchError(TeddyError):
    """Raised when a remote resource is known to be unfetchable.

    The message states the recorded reason, so a caught error can surface it
    directly instead of hiding the failure behind a success-shaped value.
    """

    def __init__(self, message: str, url: str):
        super().__init__(message)
        self.url = url


class AgentCatalogError(TeddyError):
    """Raised when the workspace's agent personas cannot be listed."""


class InvalidSessionNameError(TeddyError):
    """Raised when a session name cannot serve as one portable path segment."""

    def __init__(self, fragment: str, reason: str):
        super().__init__(f"Invalid session name '{fragment}': {reason}")
        self.fragment = fragment
        self.reason = reason


class EmptyModelResponseError(TeddyError):
    """Raised when a model completion returns empty or whitespace-only content.

    The default message is the single source of the canonical observation plus
    directive hint: the failure report and the replan context both carry it.
    """

    DEFAULT_MESSAGE = (
        "Empty model response. **Hint:** This often happens due to exhausting "
        "the model's thinking budget. Focus on the highest-priority item only "
        "for this turn."
    )

    def __init__(self, message: str = DEFAULT_MESSAGE):
        super().__init__(message)


class InvalidModeActionError(TeddyError):
    """Raised when a mode's allow-list names an unsupported action.

    The seven actionable actions are the only allow-list members; ``MESSAGE``
    and any unknown name fail here so a bad config never silently widens or
    breaks the guard.
    """

    def __init__(self, mode_name: str, invalid_actions: Sequence[str]):
        names = ", ".join(sorted(invalid_actions))
        super().__init__(
            f"Action mode '{mode_name}' lists unsupported action(s): {names}."
        )
        self.mode_name = mode_name
        self.invalid_actions = tuple(invalid_actions)


class UnknownModeError(TeddyError):
    """Raised when a requested mode name matches no built-in or configured mode."""

    def __init__(self, requested: str, available: Sequence[str]):
        names = ", ".join(sorted(available)) or "(none)"
        super().__init__(
            f"Unknown action mode '{requested}'. Available modes: {names}."
        )
        self.requested = requested
        self.available = tuple(available)


class StoredModeUnavailableError(TeddyError):
    """Raised when a session's stored action mode no longer exists in config."""

    def __init__(self, mode_name: str, available: Sequence[str]):
        names = ", ".join(sorted(available)) or "(none)"
        super().__init__(
            f"Session action mode '{mode_name}' is no longer available. "
            f"Pass --mode to choose one of: {names}, or restore the mode in "
            ".teddy/config.yaml."
        )
        self.mode_name = mode_name
        self.available = tuple(available)


class PromptTemplateError(TeddyError):
    """Raised when the bundled MRP template fails to compile or render."""

    def __init__(self, message: str):
        super().__init__(f"Prompt template error: {message}")
