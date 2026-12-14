"""Coordinator owning the single cached-fetch workflow for remote content."""

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Mapping, Optional, Sequence

from teddy_executor.core.domain.models import CachedWebContent
from teddy_executor.core.domain.models.config_schema import ReadConfig
from teddy_executor.core.domain.models.exceptions import (
    WebContentCacheError,
    WebContentFetchError,
)
from teddy_executor.core.ports.outbound.config_service import IConfigService
from teddy_executor.core.ports.outbound.web_content_cache import IWebContentCache
from teddy_executor.core.ports.outbound.web_scraper import WebScraper as IWebScraper
from teddy_executor.core.utils.images import (
    build_image_attachment,
    image_reference_line,
)
from teddy_executor.core.utils.pdf import cap_extracted_text

logger = logging.getLogger(__name__)

# Bounds concurrent network fetches within one batch. A code constant rather
# than a configurable setting, matching the fixed pool the legacy cache path
# used; the batch never allocates more workers than it has misses.
MAX_FETCH_WORKERS = 5


class WebContentService:
    """Resolves remote resources through one session-scoped cache.

    Every surface that reads a remote resource goes through this coordinator, so
    the cache is consulted in one place and a stored body is always the fetched
    body verbatim.
    """

    def __init__(
        self,
        web_scraper: IWebScraper,
        cache: IWebContentCache,
        config_service: Optional[IConfigService] = None,
    ) -> None:
        self._web_scraper = web_scraper
        self._cache = cache
        self._config_service = config_service

    def fetch_one(
        self,
        url: str,
        *,
        session_root: Optional[str] = None,
        truncate: bool = True,
    ) -> str:
        """Resolve one URL through the session cache, retrying a recorded failure.

        An explicit single-URL read re-attempts a URL the session recorded as
        dead, because a failure may be transient; the fresh outcome replaces the
        recorded one. A blank stored body is treated the same way. Assembly is a
        different surface and never re-fetches a dead URL.

        Args:
            url: The absolute URL to resolve.
            session_root: The session directory, or None when no session is in scope.
            truncate: Whether to cap the returned body at ``read.max_lines``. A
                capped return carries the announced truncation notice, while the
                stored body is always the full fetched text.

        Returns:
            The URL's body, capped when ``truncate`` is True, or the one-line
            reference for a fetched image.

        Raises:
            WebContentFetchError: This attempt yielded no content, either because
                the URL stayed dead or because the page held no extractable text.
                The message states the reason this attempt recorded, so the caller
                knows why.
        """
        assert url, "fetch_one requires a non-empty URL"
        entries = self._cache.load_entries(session_root)
        record = entries.get(url)
        if record is None or record.is_failure or self._serves_no_content(record):
            record = self._resolve_fresh(url)
            self._merge_entries(session_root, {url: record})
        if record.is_failure:
            raise WebContentFetchError(record.failure_reason, url=url)
        if record.is_image:
            return image_reference_line(
                build_image_attachment(url, record.image_payload)
            )
        body = record.body
        if not truncate:
            return body
        return cap_extracted_text(body, self._read_budget())

    def fetch_many(
        self, urls: Sequence[str], *, session_root: Optional[str] = None
    ) -> dict[str, CachedWebContent]:
        """Resolve every requested URL, caching each successful fetch.

        Args:
            urls: Absolute URLs; duplicates are resolved once.
            session_root: The session directory, or None when no session is in scope.

        Returns:
            One fetch outcome record per requested URL, stating either its body or
            why it could not be fetched. A cache hit is returned verbatim, because
            the cache holds outcomes rather than bodies. A fresh failure is
            recorded like a fresh body, so the session pays for a dead URL once
            and every later assembly still states its reason. A cached blank body
            reads as a miss, because a blank block carries nothing to embed and
            the page may extract correctly now. No body is capped, because
            assembly embeds cached content verbatim.
        """
        entries = self._cache.load_entries(session_root)
        outcomes: dict[str, CachedWebContent] = {}
        misses: list[str] = []
        for url in dict.fromkeys(urls):
            record = entries.get(url)
            if record is not None and not self._serves_no_content(record):
                outcomes[url] = record
            else:
                misses.append(url)
        if misses:
            fetched = self._fetch_uncached(misses)
            if fetched:
                self._merge_entries(session_root, fetched)
            outcomes.update(fetched)
        return outcomes

    def _fetch_uncached(self, urls: Sequence[str]) -> dict[str, CachedWebContent]:
        """Fetch every URL concurrently, recording one outcome per URL."""
        workers = min(MAX_FETCH_WORKERS, len(urls))
        outcomes: dict[str, CachedWebContent] = {}
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(self._resolve_fresh, url): url for url in urls}
            for future in as_completed(futures):
                outcomes[futures[future]] = future.result()
        return outcomes

    def _read_budget(self) -> int:
        """Resolve the read budget, falling back to the schema default."""
        if self._config_service is None:
            return ReadConfig.max_lines
        budget = self._config_service.get_setting(
            "read.max_lines", ReadConfig.max_lines
        )
        return budget if isinstance(budget, int) else ReadConfig.max_lines

    def _merge_entries(
        self, session_root: Optional[str], entries: Mapping[str, CachedWebContent]
    ) -> None:
        """Persist fetch outcomes, tolerating a cache write failure.

        Losing a completed fetch to a cache write failure is the worse outcome,
        so the failure is logged and the fetched body is still handed back.
        """
        try:
            self._cache.merge_entries(session_root, entries)
        except WebContentCacheError as exc:
            logger.warning(
                "Could not persist the session content cache for %s: %s",
                session_root,
                exc,
            )

    @staticmethod
    def _serves_no_content(record: CachedWebContent) -> bool:
        """Whether a body record holds nothing worth serving.

        A recorded failure is a served outcome, because the session already
        learned why the URL is dead; the fetch surfaces decide separately
        whether to retry it. A recorded image is likewise served: it carries no
        text to strip, so it is never re-fetched. A blank body is a miss: an
        empty block carries no information and the page may extract correctly
        now, so the record is fetched once more.
        """
        if record.is_failure or record.is_image:
            return False
        return not record.body.strip()

    def _resolve_fresh(self, url: str) -> CachedWebContent:
        """Resolve one URL, recording a blank extraction as a stated failure.

        The scraper port documents that it raises on network and HTTP failures
        and returns a body or image outcome otherwise, so that raise surface is
        expected rather than a defect. One unreachable URL must not abort a
        whole payload, so the failure becomes a record the payload renders as
        ``--- FETCH FAILED: <reason> ---``. An exception whose message states
        nothing falls back to its type name, because a marker naming no cause
        states nothing either.

        An empty extracted body is the adapter reporting that the page held no
        extractable text. It is recorded as a failure rather than as a
        successful body, because an empty body carries no information while a
        stored one is embedded as an empty block for the rest of the session.

        Failures are recorded at DEBUG: the console runs at the default INFO
        level, so nothing reaches the operator, while a DEBUG run still shows the
        URL and the reason. ``exc_info`` stays off, because at ``%(message)s`` the
        handler would print the trace in full and read like a crash for a failure
        the coordinator deliberately tolerates.
        """
        try:
            outcome = self._web_scraper.fetch_outcome(url)
        except Exception as exc:  # Documented raise surface of the scraper port.
            reason = str(exc).strip() or type(exc).__name__
            logger.debug("Fetching %s failed; recording the reason: %s", url, reason)
            return CachedWebContent.of_failure(reason)
        if outcome.is_image:
            return outcome
        body = outcome.body
        if not body.strip():
            reason = "the page yielded no extractable text"
            logger.debug(
                "Fetching %s produced no text; recording the reason: %s", url, reason
            )
            return CachedWebContent.of_failure(reason)
        return CachedWebContent.of_body(body)
