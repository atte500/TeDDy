"""In-memory fake for the ``IWebScraper`` outbound port.

Mirrors ``fake_pdf_extractor``: a small hand-written double that returns scripted
bodies and records every call, so wiring, core, and adapter tests can drive the
cache-hit, cache-miss, and fetch-failure branches deterministically without
network access.
"""

from __future__ import annotations

from typing import Any, Mapping, Optional

from teddy_executor.core.domain.models import CachedWebContent


class FakeWebScraper:
    """Deterministic ``IWebScraper`` double for harness-driven tests.

    Scripts one body per URL, one image payload per URL, and one exception per
    URL, and records every call as ``(url, kwargs)`` so a test can assert
    exactly how a surface asked for content. An unscripted URL fails loudly,
    because a silently empty body would let a mis-scripted test pass.
    """

    def __init__(
        self,
        contents: Optional[Mapping[str, str]] = None,
        failures: Optional[Mapping[str, BaseException]] = None,
        images: Optional[Mapping[str, tuple[str, bytes]]] = None,
    ) -> None:
        self._contents: dict[str, str] = dict(contents or {})
        self._failures: dict[str, BaseException] = dict(failures or {})
        self._images: dict[str, tuple[str, bytes]] = dict(images or {})
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def get_content(self, url: str, **kwargs: Any) -> str:
        self.calls.append((url, dict(kwargs)))
        if url in self._failures:
            raise self._failures[url]
        assert url in self._contents, f"FakeWebScraper received unscripted URL: {url}"
        return self._contents[url]

    def fetch_outcome(self, url: str, **kwargs: Any) -> CachedWebContent:
        self.calls.append((url, dict(kwargs)))
        if url in self._failures:
            raise self._failures[url]
        if url in self._images:
            media_type, payload = self._images[url]
            return CachedWebContent.of_image(media_type, payload)
        assert url in self._contents, f"FakeWebScraper received unscripted URL: {url}"
        return CachedWebContent.of_body(self._contents[url])
