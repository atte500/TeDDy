from typing import Protocol, runtime_checkable

from teddy_executor.core.domain.models import CachedWebContent


@runtime_checkable
class WebScraper(Protocol):
    """
    An outbound port for fetching content from a web URL.
    """

    def get_content(self, url: str, **_kwargs) -> str:
        """
        Fetches the content from the given URL.

        Args:
            url: The URL to fetch content from.
            **_kwargs: Optional extraction hints (e.g., include_comments=True).

        Returns:
            The content of the page as a string, verbatim, or the one-line
            reference line when the response is an image, so an image read
            returns text either way. Capping what a caller receives is the
            coordinator's job, not the adapter's. An empty string means only
            that the page was fetched and yielded no extractable text; it never
            stands in for a fetch that failed.

        Raises:
            ImageFormatError: The fetched bytes are a multi-frame GIF, rejected
                asking for a still frame.
            WebContentFetchError: The URL could not be fetched. The reason
                leads with the URL host and names the most informative cause:
                an origin HTTP status, a proxy refusal, a timeout, or a
                connection failure (a malformed URL names its own exception
                type instead of a network fault).
            PdfExtractionError: A fetched PDF payload could not be parsed into
                its text layer.
        """
        ...

    def fetch_outcome(self, url: str, **_kwargs) -> CachedWebContent:
        """
        Fetches ``url`` and returns its structured outcome.

        The outcome states the extracted text as a body or an image's sniffed
        media type and raw bytes. A caller that needs the payload cannot rebuild
        it from ``get_content``'s reference line, so this method is the only
        carrier of raw image bytes. A fetch that fails raises exactly as
        ``get_content`` does; the coordinator records the failure.

        Args:
            url: The URL to fetch content from.
            **_kwargs: Optional extraction hints.

        Returns:
            A body outcome holding the extracted text, or an image outcome
            holding the sniffed media type and raw bytes.

        Raises:
            ImageFormatError: The fetched bytes are a multi-frame GIF, rejected
                asking for a still frame.
            WebContentFetchError: The URL could not be fetched.
            PdfExtractionError: A fetched PDF payload could not be parsed into
                its text layer.
        """
        ...
