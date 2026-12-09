"""Sandbox replica of ``WebContentService`` with the blank-body fix.

A faithful copy of ``src/teddy_executor/core/services/web_content_service.py``
except for the blank-body rule under test:

- ``_resolve_fresh`` (formerly ``_fetch_verbatim``) records an empty extracted
  body as a stated ``of_failure`` outcome instead of a successful
  ``of_body("")``, because an empty body carries no information.
- ``_serves_no_content`` treats a cached *blank body* as a miss, so a session
  poisoned before the fix re-fetches once and heals. A recorded failure is
  still served from the cache, so a dead URL is not retried.

Every dependency is resolved from the real ``src/`` package; only this module's
class is swapped in by the proof script.
"""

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
from teddy_executor.core.utils.pdf import cap_extracted_text

logger = logging.getLogger(__name__)

MAX_FETCH_WORKERS = 5

_EMPTY_BODY_REASON = "the page yielded no extractable text"


class WebContentService:
    """Resolves remote resources through one session-scoped cache."""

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
        """Resolve one URL through the session cache, healing a blank body."""
        assert url, "fetch_one requires a non-empty URL"
        entries = self._cache.load_entries(session_root)
        record = entries.get(url)
        if record is None or self._serves_no_content(record):
            record = self._resolve_fresh(url)
            self._merge_entries(session_root, {url: record})
        if record.is_failure:
            raise WebContentFetchError(record.failure_reason, url=url)
        body = record.body
        if not truncate:
            return body
        return cap_extracted_text(body, self._read_budget())

    def fetch_many(
        self, urls: Sequence[str], *, session_root: Optional[str] = None
    ) -> dict[str, CachedWebContent]:
        """Resolve every requested URL, healing blank cached bodies."""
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
        """Persist fetch outcomes, tolerating a cache write failure."""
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
        """Whether a body record is blank and carries nothing to serve.

        A recorded failure answers from the cache; a blank body does not, so it
        reads as a miss and is re-fetched once. A page that is still blank then
        becomes a recorded failure and is never retried.
        """
        return not record.is_failure and not record.body.strip()

    def _resolve_fresh(self, url: str) -> CachedWebContent:
        """Resolve one URL, recording a blank extraction as a stated failure."""
        try:
            body = self._web_scraper.get_content(url)
        except Exception as exc:  # Documented raise surface of the scraper port.
            reason = str(exc).strip() or type(exc).__name__
            logger.debug("Fetching %s failed; recording the reason: %s", url, reason)
            return CachedWebContent.of_failure(reason)
        if not body.strip():
            logger.debug(
                "Fetching %s produced no text; recording the reason: %s",
                url,
                _EMPTY_BODY_REASON,
            )
            return CachedWebContent.of_failure(_EMPTY_BODY_REASON)
        return CachedWebContent.of_body(body)
