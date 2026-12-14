from dataclasses import dataclass
from enum import Enum
from urllib.parse import urlsplit

from teddy_executor.adapters.outbound.suppressed_logging import suppressed_logging
from teddy_executor.core.domain.models import CachedWebContent
from teddy_executor.core.domain.models.exceptions import (
    ImageFormatError,
    WebContentFetchError,
)
from teddy_executor.core.ports.outbound.config_service import IConfigService
from teddy_executor.core.ports.outbound.pdf_extractor import IPdfExtractor
from teddy_executor.core.ports.outbound.web_scraper import WebScraper
from teddy_executor.core.utils.images import (
    build_image_attachment,
    image_reference_line,
    is_animated_gif,
    sniff_media_type,
)
from teddy_executor.core.utils.pdf import is_pdf_source


MIN_GITHUB_CONTENT_LENGTH = 10
HTTP_BAD_REQUEST = 400
HTTP_FORBIDDEN = 403
HTTP_NOT_ACCEPTABLE = 406
HTTP_TOO_MANY_REQUESTS = 429
HTTP_INTERNAL_SERVER_ERROR = 500


class _FetchCause(Enum):
    """Why one fetch attempt left its URL unanswered."""

    ORIGIN_STATUS = "origin status"
    PROXY_REFUSAL = "proxy refusal"
    TIMEOUT = "timeout"
    CONNECTION_FAILURE = "connection failure"
    REQUEST_REJECTED = "request rejected"


# When attempts disagree, the reason prefers the most informative cause: a
# recorded origin status proves the request left the process, a proxy refusal
# names the operator's own egress layer, a timeout distinguishes a slow origin
# from a blocked route, a bare connection failure is the least specific, and a
# request rejected before it connected is the least informative of all.
_CAUSE_INFORMATIVENESS = {
    _FetchCause.ORIGIN_STATUS: 4,
    _FetchCause.PROXY_REFUSAL: 3,
    _FetchCause.TIMEOUT: 2,
    _FetchCause.CONNECTION_FAILURE: 1,
    _FetchCause.REQUEST_REJECTED: 0,
}


@dataclass(frozen=True)
class _Answered:
    """A response the origin answered; the body may be empty.

    ``raw`` holds the bytes the origin returned, so the fetch edge can classify
    an image response by its magic bytes before any text extraction.
    """

    body: str
    raw: bytes = b""


@dataclass(frozen=True)
class _Unanswered:
    """A fetch that left its URL unanswered, naming the cause it recorded."""

    cause: _FetchCause
    status: int | None = None
    exception: Exception | None = None


_FetchOutcome = _Answered | _Unanswered


def _more_informative(
    current: _Unanswered | None, candidate: _Unanswered
) -> _Unanswered:
    """Keep the unanswered outcome whose cause carries more information."""
    if current is None:
        return candidate
    if _CAUSE_INFORMATIVENESS[candidate.cause] > _CAUSE_INFORMATIVENESS[current.cause]:
        return candidate
    return current


class WebScraperAdapter(WebScraper):
    """
    An adapter that implements the WebScraper port using requests and trafilatura.
    """

    def __init__(
        self,
        config_service: IConfigService | None = None,
        pdf_extractor: IPdfExtractor | None = None,
    ):
        self._config_service = config_service
        self._pdf_extractor = pdf_extractor

    def _get_trafilatura(self):
        """Lazy-load trafilatura to keep CLI startup fast."""
        import trafilatura

        return trafilatura

    def _get_bs4(self):
        """Lazy-load BeautifulSoup to keep CLI startup fast."""
        from bs4 import BeautifulSoup

        return BeautifulSoup

    def _extract_github_conversation(self, html: str) -> str:
        """
        Extracts issue or pull request content and comments from GitHub HTML.
        Uses a hybrid strategy: JSON-embedded data (primary) and CSS selectors (fallback).
        """
        import json

        soup = self._get_bs4()(html, "html.parser")

        # 1. Primary: Try high-fidelity extraction from embedded JSON data
        scripts = soup.find_all("script", type="application/json")
        for script in scripts:
            if not script.string:
                continue
            try:
                data = json.loads(script.string)
                result = self._parse_github_json(data)
                if result:
                    return result
            except (json.JSONDecodeError, TypeError, AttributeError):
                continue

        # 2. Fallback: CSS-based scraping
        return self._scrape_github_html(soup)

    def _find_key_recursive(self, obj, target_key):
        """Recursively search for a key in a nested dictionary/list."""
        if isinstance(obj, dict):
            if target_key in obj:
                return obj[target_key]
            for v in obj.values():
                res = self._find_key_recursive(v, target_key)
                if res:
                    return res
        elif isinstance(obj, list):
            for item in obj:
                res = self._find_key_recursive(item, target_key)
                if res:
                    return res
        return None

    def _gather_edges_recursive(self, obj, edges_out: list):
        """Recursively gather all 'edges' lists into the output list."""
        if isinstance(obj, dict):
            if "edges" in obj and isinstance(obj["edges"], list):
                edges_out.extend(obj["edges"])
            for v in obj.values():
                self._gather_edges_recursive(v, edges_out)
        elif isinstance(obj, list):
            for i in obj:
                self._gather_edges_recursive(i, edges_out)

    def _parse_github_json(self, data: dict) -> str | None:
        """Helper to recursively find and parse issue/PR data from JSON."""
        container = self._find_key_recursive(data, "issue") or self._find_key_recursive(
            data, "pullRequest"
        )
        if not container or not isinstance(container, dict):
            return None

        title = (
            container.get("title")
            or container.get("titleHtml")
            or container.get("titleText")
            or "Unknown Title"
        )
        body = container.get("body") or container.get("bodyHTML", "")

        all_edges: list[dict] = []
        self._gather_edges_recursive(data, all_edges)

        comments = []
        seen_ids = set()
        for edge in all_edges:
            node = edge.get("node", {}) if isinstance(edge, dict) else {}
            node_id = node.get("id")
            if node_id and node_id not in seen_ids:
                if node.get("__typename") in [
                    "IssueComment",
                    "PullRequestReview",
                    "PullRequestReviewComment",
                ]:
                    seen_ids.add(node_id)
                    author = node.get("author", {}).get("login", "unknown")
                    c_body = node.get("body") or node.get("bodyHTML") or ""
                    comments.append(
                        f"### {node.get('__typename')} by {author}\n{c_body}\n\n"
                    )

        return f"# {title}\n\n## Description\n{body}\n\n" + "".join(comments)

    def _scrape_github_html(self, soup) -> str:
        """Helper for CSS-based fallback scraping."""
        title_elem = soup.select_one(".markdown-title") or soup.select_one(
            ".gh-header-title"
        )
        title = title_elem.get_text(strip=True) if title_elem else "GitHub Content"

        bodies = soup.select(".markdown-body")
        content_blocks = []
        for i, block in enumerate(bodies):
            text = block.get_text(separator="\n", strip=True)
            if len(text) > MIN_GITHUB_CONTENT_LENGTH:
                label = "Description" if i == 0 else f"Comment {i}"
                content_blocks.append(f"## {label}\n{text}\n\n")

        return f"# {title}\n\n" + "".join(content_blocks)

    def _is_retryable_error(self, status_code: int | None) -> bool:
        """Determines if an HTTP error is transient and should be retried."""
        if not status_code:
            return True
        # Retry on 5xx (server errors) or 429 (Too Many Requests)
        return (
            status_code >= HTTP_INTERNAL_SERVER_ERROR
            or status_code == HTTP_TOO_MANY_REQUESTS
        )

    def _fetch_with_ua(self, url: str, ua: str, max_retries: int) -> _FetchOutcome:
        """Attempt one User-Agent fetch, retrying transient failures.

        Returns ``_Answered`` for any response the origin answered, including an
        empty body, or ``_Unanswered`` naming why the URL stayed unanswered. A
        403/406 answer records an origin status the rotation lets the trafilatura
        fallback recover; any other HTTP status is an origin status that
        suppresses it. Connection-layer causes keep the same retry-and-backoff
        budget they had before the reason was surfaced.
        """
        import requests
        import time

        headers = {
            "User-Agent": ua,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.9",
            "Accept-Encoding": "gzip, deflate, br",
            "DNT": "1",
            "Connection": "keep-alive",
            "Upgrade-Insecure-Requests": "1",
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Site": "none",
            "Sec-Fetch-User": "?1",
        }

        for attempt in range(max_retries):
            try:
                response = requests.get(url, headers=headers, timeout=5)
                response.raise_for_status()
                return _Answered(response.text, response.content)
            except requests.exceptions.HTTPError as error:
                status_code = getattr(error.response, "status_code", None)
                # 403/406 signal a need for UA rotation, not same-UA retry.
                if (
                    status_code not in [HTTP_FORBIDDEN, HTTP_NOT_ACCEPTABLE]
                    and self._is_retryable_error(status_code)
                    and attempt < max_retries - 1
                ):
                    time.sleep(2**attempt)
                    continue
                return _Unanswered(
                    _FetchCause.ORIGIN_STATUS, status=status_code, exception=error
                )
            except (
                requests.exceptions.ConnectionError,
                requests.exceptions.Timeout,
            ) as error:
                if attempt < max_retries - 1:
                    time.sleep(2**attempt)
                    continue
                return _Unanswered(
                    self._classify_transport_failure(error), exception=error
                )
            except Exception as error:
                # Anything else failed before a response arrived: a malformed
                # URL, an unsupported scheme, or an unexpected fault. Name it
                # rather than claim a network refusal the operator cannot act on.
                return _Unanswered(_FetchCause.REQUEST_REJECTED, exception=error)
        return _Unanswered(_FetchCause.CONNECTION_FAILURE)

    @staticmethod
    def _classify_transport_failure(error: Exception) -> _FetchCause:
        """Map a connection-layer exception to the cause it reports."""
        import requests

        if isinstance(error, requests.exceptions.ProxyError):
            return _FetchCause.PROXY_REFUSAL
        if isinstance(error, requests.exceptions.Timeout):
            return _FetchCause.TIMEOUT
        return _FetchCause.CONNECTION_FAILURE

    def _fetch_with_rotation(self, url: str) -> tuple[str, bytes]:
        """Fetch a page's decoded body and raw bytes through the UA rotation.

        The body drives text extraction and ``raw`` carries the origin's bytes so
        an image response is classified before extraction; the trafilatura
        fallback yields text alone and leaves ``raw`` empty. An answered response
        stops the rotation at once, even when its body is empty, because the
        origin answered and an empty body is an extraction outcome rather than a
        failure. When no User-Agent is answered, the trafilatura fallback is
        tried unless the recorded cause is an origin status the rotation already
        treated as terminal (anything but 403/406). If nothing answers, the most
        informative recorded cause is raised as a host-prefixed
        ``WebContentFetchError``.
        """
        user_agents = [
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, Gecko) Chrome/124.0.0.0 Safari/537.36",
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, Gecko) Chrome/121.0.0.0 Safari/537.36",
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, Gecko) Chrome/122.0.0.0 Safari/537.36",
            "Mozilla/5.0 (iPhone; CPU iPhone OS 17_4_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, Gecko) Version/17.4.1 Mobile/15E148 Safari/604.1",
        ]

        max_retries = self._max_scraper_retries()

        unanswered: _Unanswered | None = None
        for ua in user_agents:
            outcome = self._fetch_with_ua(url, ua, max_retries)
            if isinstance(outcome, _Answered):
                return outcome.body, outcome.raw
            unanswered = _more_informative(unanswered, outcome)

        assert unanswered is not None, (
            "the User-Agent rotation always attempts at least one agent"
        )

        if not self._suppresses_fallback(unanswered):
            fallback = self._get_trafilatura().fetch_url(url)
            if fallback:
                return fallback, b""

        raise WebContentFetchError(self._unanswered_reason(url, unanswered), url=url)

    @staticmethod
    def _suppresses_fallback(unanswered: _Unanswered) -> bool:
        """Whether the recorded cause forbids the trafilatura fallback.

        A 403/406 origin answer is the rotation trigger the fallback exists to
        recover, so it permits the fallback; any other origin status is terminal
        and suppresses it. A request rejected before it connected (a malformed
        URL, an unsupported scheme) cannot be recovered by re-fetching it, so it
        also suppresses the fallback. Every connection-layer cause (proxy,
        timeout, connection) permits it, because trafilatura may still reach the
        origin.
        """
        if unanswered.cause is _FetchCause.ORIGIN_STATUS:
            return unanswered.status not in (HTTP_FORBIDDEN, HTTP_NOT_ACCEPTABLE)
        return unanswered.cause is _FetchCause.REQUEST_REJECTED

    def _unanswered_reason(self, url: str, unanswered: _Unanswered) -> str:
        """Build a host-prefixed, single-line reason naming the fetch cause.

        The host comes from ``urlsplit`` so userinfo and query strings never
        reach the reason's prefix, and the detail is scrubbed of those same
        secrets, so a failure marker never echoes a credential into the payload.
        """
        host = urlsplit(url).hostname or url
        if unanswered.cause is _FetchCause.ORIGIN_STATUS:
            if unanswered.status:
                return f"{host}: HTTP {unanswered.status}"
            return f"{host}: an HTTP error"
        detail = self._sanitized_detail(url, unanswered.exception)
        if unanswered.cause is _FetchCause.PROXY_REFUSAL:
            return f"{host}: the proxy refused the request ({detail})"
        if unanswered.cause is _FetchCause.TIMEOUT:
            return f"{host}: the request timed out ({detail})"
        if unanswered.cause is _FetchCause.REQUEST_REJECTED:
            type_name = (
                type(unanswered.exception).__name__
                if unanswered.exception is not None
                else "Error"
            )
            return f"{host}: {type_name}: {detail}"
        return f"{host}: the connection failed ({detail})"

    @classmethod
    def _sanitized_detail(cls, url: str, exception: Exception | None) -> str:
        """Describe an exception without echoing the URL's credentials.

        A ``requests`` exception often repeats the request URL, query string
        included, so its text is scrubbed of the URL's userinfo and query before
        it reaches a failure marker. An exception whose message states nothing
        falls back to its type name, because a marker naming no cause states
        nothing either.
        """
        if exception is None:
            return "no detail recorded"
        detail = str(exception).strip() or type(exception).__name__
        return cls._strip_url_secrets(url, detail)

    @staticmethod
    def _strip_url_secrets(url: str, detail: str) -> str:
        """Redact the URL's userinfo and query string from ``detail``."""
        parts = urlsplit(url)
        redactions: list[str] = []
        if parts.username or parts.password:
            userinfo = parts.username or ""
            if parts.password:
                userinfo = f"{userinfo}:{parts.password}"
            redactions.append(f"{userinfo}@")
        if parts.query:
            redactions.append(parts.query)
        for secret in redactions:
            if secret:
                detail = detail.replace(secret, "[redacted]")
        return detail

    def _handle_github_raw(self, url: str) -> str | None:
        """Handles specialized fetching for GitHub raw content with retries."""
        import requests
        import time

        is_raw_github = url.startswith("https://raw.githubusercontent.com/")
        is_github_blob = url.startswith("https://github.com/") and "/blob/" in url

        if not (is_raw_github or is_github_blob):
            return None

        target_url = (
            url.replace("github.com", "raw.githubusercontent.com").replace(
                "/blob/", "/"
            )
            if is_github_blob
            else url
        )

        max_retries = self._max_scraper_retries()

        for attempt in range(max_retries):
            try:
                response = requests.get(
                    target_url,
                    headers={
                        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, Gecko) Chrome/124.0.0.0 Safari/537.36"
                    },
                    timeout=5,
                )
                response.raise_for_status()
                return response.text
            except (
                requests.exceptions.HTTPError,
                requests.exceptions.ConnectionError,
                requests.exceptions.Timeout,
            ) as e:
                if attempt < max_retries - 1:
                    status_code = getattr(
                        getattr(e, "response", None), "status_code", None
                    )
                    # Don't retry on most 4xx
                    if (
                        status_code
                        and HTTP_BAD_REQUEST <= status_code < HTTP_INTERNAL_SERVER_ERROR
                        and status_code not in [HTTP_FORBIDDEN, HTTP_TOO_MANY_REQUESTS]
                    ):
                        raise
                    time.sleep(2**attempt)
                    continue
                raise
        return None

    def _max_scraper_retries(self) -> int:
        """Resolves the configured retry budget, defaulting to three attempts."""
        if not self._config_service:
            return 3
        val = self._config_service.get_setting("research.max_scraper_retries", 3)
        if val is None:
            return 3
        return int(val)

    def _fetch_pdf_bytes(self, url: str) -> bytes:
        """Fetches a PDF payload as raw bytes, retrying known transient failures."""
        import requests
        import time

        headers = {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, Gecko) Chrome/124.0.0.0 Safari/537.36",
            "Accept": "application/pdf,*/*",
        }
        max_retries = self._max_scraper_retries()
        last_error: Exception | None = None

        for attempt in range(max_retries):
            try:
                response = requests.get(url, headers=headers, timeout=5)
                response.raise_for_status()
                return response.content
            except (
                requests.exceptions.HTTPError,
                requests.exceptions.ConnectionError,
                requests.exceptions.Timeout,
            ) as error:
                last_error = error
                if attempt < max_retries - 1:
                    time.sleep(2**attempt)

        assert last_error is not None, (
            "retry budget must attempt a PDF fetch at least once"
        )
        raise last_error

    def _handle_pdf(self, url: str) -> str:
        """Extracts the text layer from a PDF URL."""
        extractor = self._pdf_extractor
        assert extractor is not None, (
            "pdf_extractor port is required for a remote PDF read"
        )
        data = self._fetch_pdf_bytes(url)
        return extractor.extract_text(data, source=url)

    def get_content(self, url: str, **_kwargs) -> str:
        """
        Fetches and extracts the content from the given URL.
        Employs a multi-stage stealth rotation to bypass automated blocking.

        Args:
            url: The URL to fetch content from.
            **_kwargs: Optional extraction hints.

        Returns:
            The extracted text content, verbatim, or the one-line reference for a
            fetched image. A fetch failure still raises, so both ``str`` consumers
            (a web READ and the reviewer preview) read text either way.
        """
        outcome = self.fetch_outcome(url, **_kwargs)
        if outcome.is_image:
            return image_reference_line(
                build_image_attachment(url, outcome.image_payload)
            )
        return outcome.body

    def fetch_outcome(self, url: str, **_kwargs) -> CachedWebContent:
        """Fetches ``url`` and returns its structured outcome.

        The origin's raw bytes are sniffed before extraction, so an image
        response is classified by its magic bytes even when the URL hides its
        format; a text response is extracted to its Markdown body. A fetch
        failure raises unchanged, so the coordinator records it.

        Suppression wraps the whole fetch: trafilatura's LOGGER messages must not
        reach the terminal. A counted, thread-safe scope is required because a
        batch of URLs is fetched concurrently (WebContentService's
        ThreadPoolExecutor); a bare enter/restore toggle is racy, since the first
        caller to exit re-opens the process-global threshold while siblings are
        still inside ``trafilatura.extract()``.
        """
        with suppressed_logging():
            return self._fetch_outcome_impl(url, **_kwargs)

    def _fetch_outcome_impl(self, url: str, **_kwargs) -> CachedWebContent:
        """Fetch ``url`` and classify it as extracted text or image bytes."""
        if is_pdf_source(url):
            return CachedWebContent.of_body(self._handle_pdf(url))

        # 1. Specialized handling for GitHub raw content
        raw_github_content = self._handle_github_raw(url)
        if raw_github_content is not None:
            return CachedWebContent.of_body(raw_github_content)

        # 2. Multi-stage Stealth Rotation for general URLs
        body, raw = self._fetch_with_rotation(url)
        image = self._sniff_image_outcome(url, raw)
        if image is not None:
            return image
        if not body:
            return CachedWebContent.of_body("")

        # 3. Rendering: GitHub conversations and trafilatura markdown extraction
        return CachedWebContent.of_body(self._render_html_content(url, body))

    @staticmethod
    def _sniff_image_outcome(url: str, raw: bytes) -> CachedWebContent | None:
        """Classify raw response bytes as an image outcome, or None for text.

        The bytes are the only authority: a URL can hide its format in a query
        string, so no suffix rule can decide. Bytes outside the supported
        signatures are not an image, so they stay on the text extraction path
        instead of smuggling an unsupported format to a provider. A multi-frame
        GIF is refused asking for a still frame, matching the local read path.
        """
        if not raw:
            return None
        try:
            media_type = sniff_media_type(raw)
        except ImageFormatError:
            return None
        if media_type == "image/gif" and is_animated_gif(raw):
            raise ImageFormatError(
                f"the image at {url} is an animated GIF; supply a still frame"
            )
        return CachedWebContent.of_image(media_type, raw)

    def _render_html_content(self, url: str, html_content: str) -> str:
        """Converts fetched HTML to markdown, routing GitHub conversations specially."""
        is_github_domain = (
            "github.com" in url or "localhost" in url or "127.0.0.1" in url
        )
        if is_github_domain and ("/issues/" in url or "/pull/" in url):
            github_content = self._extract_github_conversation(html_content)
            if github_content:
                return github_content

        return self._extract_markdown(url, html_content) or ""

    def _extract_markdown(self, url: str, html_content: str) -> str | None:
        """Extracts markdown, retrying once with recall when the strict pass is empty.

        trafilatura's strict heuristics occasionally reject a page that is
        perfectly extractable, yielding nothing. A single ``favor_recall=True``
        pass recovers those pages at the cost of one extra extraction; a page
        still empty after both passes is genuinely unextractable.
        """
        trafilatura = self._get_trafilatura()
        content = self._run_trafilatura_extract(
            trafilatura, url, html_content, favor_recall=False
        )
        if content:
            return content
        return self._run_trafilatura_extract(
            trafilatura, url, html_content, favor_recall=True
        )

    @staticmethod
    def _run_trafilatura_extract(
        trafilatura, url: str, html_content: str, *, favor_recall: bool
    ) -> str | None:
        """Runs one trafilatura markdown extraction pass with the shared options."""
        return trafilatura.extract(
            html_content,
            url=url,
            output_format="markdown",
            include_links=True,
            include_formatting=True,
            favor_recall=favor_recall,
            include_comments=True,
            include_tables=True,
        )
