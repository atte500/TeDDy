"""Unit tests for the coordinator owning the cached remote-fetch workflow."""

import logging
import threading
from typing import Any, Mapping

import pytest

from teddy_executor.core.domain.models import CachedWebContent
from teddy_executor.core.domain.models.config_schema import ReadConfig
from teddy_executor.core.domain.models.exceptions import (
    PdfExtractionError,
    WebContentCacheError,
    WebContentFetchError,
)
from teddy_executor.core.services.web_content_service import WebContentService
from teddy_executor.core.utils.pdf import cap_extracted_text
from tests.harness.setup.fake_web_content_cache import FakeWebContentCache
from tests.harness.setup.fake_web_scraper import FakeWebScraper

PDF_URL = "https://example.com/report.pdf"
OTHER_URL = "https://example.com/other.pdf"
SESSION_ROOT = ".teddy/sessions/demo/first"
TEN_LINE_BODY = "\n".join(f"line {index}" for index in range(1, 11))
BARRIER_TIMEOUT_SECONDS = 5
# The exact shape the scraper adapter raises: host first, then the cause.
ADAPTER_REASON = (
    "example.com: the proxy refused the request (ProxyError: proxy unavailable)"
)


class _BudgetConfig:
    """Serves one read budget through the config service setting shape."""

    def __init__(self, max_lines: int) -> None:
        self._max_lines = max_lines

    def get_setting(self, key: str, default: Any = None) -> Any:
        return self._max_lines if key == "read.max_lines" else default


class _ConcurrencyProbeScraper:
    """Fails unless every URL's fetch is in flight at the same moment.

    Each call parks on a shared barrier, so a sequential coordinator blocks
    until the barrier breaks while a concurrent one releases it immediately.
    The peak in-flight count is the assertion's subject; the timeout only
    bounds a failing run.
    """

    def __init__(self, contents: Mapping[str, str]) -> None:
        self._contents = dict(contents)
        self._lock = threading.Lock()
        parties = len(self._contents)
        self._barrier = threading.Barrier(parties, timeout=BARRIER_TIMEOUT_SECONDS)
        self._in_flight = 0
        self.max_in_flight = 0

    def fetch_outcome(self, url: str, **_kwargs: Any) -> CachedWebContent:
        with self._lock:
            self._in_flight += 1
            self.max_in_flight = max(self.max_in_flight, self._in_flight)
        self._barrier.wait()
        with self._lock:
            self._in_flight -= 1
        return CachedWebContent.of_body(self._contents[url])


def _service(scraper, cache, config=None) -> WebContentService:
    return WebContentService(web_scraper=scraper, cache=cache, config_service=config)


def test_cached_body_is_served_without_a_fetch():
    scraper = FakeWebScraper(contents={PDF_URL: "fresh body"})
    cache = FakeWebContentCache(
        entries={PDF_URL: CachedWebContent.of_body("cached body")}
    )

    result = _service(scraper, cache).fetch_one(PDF_URL, session_root=SESSION_ROOT)

    assert result == "cached body"
    assert scraper.calls == []
    assert cache.merge_calls == []


def test_a_cached_failure_is_retried_once_and_heals():
    """An explicit single read re-attempts a URL the session recorded as dead.

    A failure may be transient, so the single-URL read path makes exactly one
    fresh attempt and replaces the recorded failure with the fetched body,
    instead of serving a stale cause forever.
    """
    reason = "405 Client Error: Method Not Allowed"
    scraper = FakeWebScraper(contents={PDF_URL: "fresh body"})
    cache = FakeWebContentCache(entries={PDF_URL: CachedWebContent.of_failure(reason)})

    result = _service(scraper, cache).fetch_one(PDF_URL, session_root=SESSION_ROOT)

    assert result == "fresh body"
    assert scraper.calls == [(PDF_URL, {})], "a recorded failure must be retried once"
    assert cache.merge_calls == [
        (SESSION_ROOT, {PDF_URL: CachedWebContent.of_body("fresh body")})
    ]


def test_a_cached_failure_retry_records_the_new_reason_when_it_fails_again():
    """A retry that fails again replaces the stale cause with the new one.

    The marker must never show a reason the current attempt did not produce, so
    a second consecutive failure records and raises the fresh reason.
    """
    old_reason = "405 Client Error: Method Not Allowed"
    new_reason = "503 Service Unavailable"
    scraper = FakeWebScraper(failures={PDF_URL: TimeoutError(new_reason)})
    cache = FakeWebContentCache(
        entries={PDF_URL: CachedWebContent.of_failure(old_reason)}
    )

    with pytest.raises(WebContentFetchError) as excinfo:
        _service(scraper, cache).fetch_one(PDF_URL, session_root=SESSION_ROOT)

    assert str(excinfo.value) == new_reason
    assert excinfo.value.url == PDF_URL
    assert scraper.calls == [(PDF_URL, {})], "a recorded failure must be retried once"
    assert cache.merge_calls == [
        (SESSION_ROOT, {PDF_URL: CachedWebContent.of_failure(new_reason)})
    ]


def test_capped_read_returns_the_announced_cap_and_stores_the_full_body():
    scraper = FakeWebScraper(contents={PDF_URL: TEN_LINE_BODY})
    cache = FakeWebContentCache()

    result = _service(scraper, cache, _BudgetConfig(3)).fetch_one(
        PDF_URL, session_root=SESSION_ROOT
    )

    # The expectation comes from the shared announced-cap helper, so the
    # notice text keeps a single owner.
    assert result == cap_extracted_text(TEN_LINE_BODY, 3)
    assert scraper.calls == [(PDF_URL, {})]
    assert cache.merge_calls == [
        (SESSION_ROOT, {PDF_URL: CachedWebContent.of_body(TEN_LINE_BODY)})
    ]


def test_capped_read_caps_a_cached_body_too():
    scraper = FakeWebScraper(contents={PDF_URL: "fresh body"})
    cache = FakeWebContentCache(
        entries={PDF_URL: CachedWebContent.of_body(TEN_LINE_BODY)}
    )

    result = _service(scraper, cache, _BudgetConfig(3)).fetch_one(
        PDF_URL, session_root=SESSION_ROOT
    )

    assert result == cap_extracted_text(TEN_LINE_BODY, 3)
    assert scraper.calls == []


def test_uncapped_read_returns_the_full_body():
    scraper = FakeWebScraper(contents={PDF_URL: TEN_LINE_BODY})
    cache = FakeWebContentCache()

    result = _service(scraper, cache, _BudgetConfig(3)).fetch_one(
        PDF_URL, session_root=SESSION_ROOT, truncate=False
    )

    assert result == TEN_LINE_BODY


def test_default_budget_comes_from_the_schema_when_no_config_is_injected():
    body = "\n".join(f"line {index}" for index in range(1, ReadConfig.max_lines + 2))
    scraper = FakeWebScraper(contents={PDF_URL: body})
    cache = FakeWebContentCache()

    result = _service(scraper, cache).fetch_one(PDF_URL, session_root=SESSION_ROOT)

    assert result == cap_extracted_text(body, ReadConfig.max_lines)


def test_a_fresh_failure_is_recorded_and_raised_with_its_reason():
    """The coordinator owns failure translation, so the reason is stated once.

    The scraper's own error becomes the recorded reason of a
    ``WebContentFetchError`` instead of escaping untranslated, and recording it
    is what stops every later turn from paying for the same dead URL.
    """
    failure = PdfExtractionError("not a pdf", source=PDF_URL)
    scraper = FakeWebScraper(failures={PDF_URL: failure})
    cache = FakeWebContentCache()

    with pytest.raises(WebContentFetchError) as excinfo:
        _service(scraper, cache).fetch_one(PDF_URL, session_root=SESSION_ROOT)

    assert str(excinfo.value) == "not a pdf"
    assert cache.merge_calls == [
        (SESSION_ROOT, {PDF_URL: CachedWebContent.of_failure("not a pdf")})
    ]


def test_fetch_one_reraises_the_adapter_host_prefixed_reason_verbatim():
    """The adapter's host-prefixed reason reaches the single-URL READ unchanged.

    The scraper raises ``WebContentFetchError`` whose message leads with the
    host; the coordinator records and re-raises that same message rather than
    rewriting it, so a single-URL READ fails loudly naming the host and cause.
    """
    failure = WebContentFetchError(ADAPTER_REASON, url=PDF_URL)
    scraper = FakeWebScraper(failures={PDF_URL: failure})
    cache = FakeWebContentCache()

    with pytest.raises(WebContentFetchError) as excinfo:
        _service(scraper, cache).fetch_one(PDF_URL, session_root=SESSION_ROOT)

    assert str(excinfo.value) == ADAPTER_REASON
    assert excinfo.value.url == PDF_URL
    assert cache.merge_calls == [
        (SESSION_ROOT, {PDF_URL: CachedWebContent.of_failure(ADAPTER_REASON)})
    ]


def test_fetch_many_records_the_adapter_host_prefixed_reason_verbatim():
    """Assembly records the adapter's host-prefixed reason for the payload marker.

    A batch fetch keeps the reason as the failure outcome, so the payload's
    ``--- FETCH FAILED: <reason> ---`` marker states the host and the cause the
    adapter reported rather than a generic message, and punctuation plus the
    parenthesised detail survive the single-line collapse.
    """
    failure = WebContentFetchError(ADAPTER_REASON, url=PDF_URL)
    scraper = FakeWebScraper(failures={PDF_URL: failure})
    cache = FakeWebContentCache()

    outcomes = _service(scraper, cache).fetch_many([PDF_URL], session_root=SESSION_ROOT)

    assert outcomes == {PDF_URL: CachedWebContent.of_failure(ADAPTER_REASON)}
    assert scraper.calls == [(PDF_URL, {})]


def test_a_blank_extraction_is_recorded_and_raised_as_a_stated_failure():
    """An empty extraction is a stated failure, never a successful empty body.

    A stored empty body would be embedded as an empty block for the rest of the
    session, so the blank return becomes a failure record whose reason reaches
    the report details and the payload.
    """
    scraper = FakeWebScraper(contents={PDF_URL: ""})
    cache = FakeWebContentCache()

    with pytest.raises(WebContentFetchError) as excinfo:
        _service(scraper, cache).fetch_one(PDF_URL, session_root=SESSION_ROOT)

    assert "no extractable text" in str(excinfo.value)
    assert scraper.calls == [(PDF_URL, {})]
    assert cache.merge_calls == [
        (
            SESSION_ROOT,
            {
                PDF_URL: CachedWebContent.of_failure(
                    "the page yielded no extractable text"
                )
            },
        )
    ]


def test_a_cached_blank_body_is_refetched_and_heals():
    """A session poisoned before the fix recovers on the next read."""
    scraper = FakeWebScraper(contents={PDF_URL: "fresh body"})
    cache = FakeWebContentCache(entries={PDF_URL: CachedWebContent.of_body("")})

    result = _service(scraper, cache).fetch_one(PDF_URL, session_root=SESSION_ROOT)

    assert result == "fresh body"
    assert scraper.calls == [(PDF_URL, {})]
    assert cache.merge_calls == [
        (SESSION_ROOT, {PDF_URL: CachedWebContent.of_body("fresh body")})
    ]


def test_a_persistently_blank_page_is_retried_on_each_single_read():
    """A recorded blank failure is retried like any other recorded failure.

    The page may extract correctly now, so each single-URL read makes one fresh
    attempt; a still-blank page stays a stated failure and re-records the reason.
    """
    scraper = FakeWebScraper(contents={PDF_URL: ""})
    cache = FakeWebContentCache(entries={PDF_URL: CachedWebContent.of_body("")})
    service = _service(scraper, cache)

    for _ in range(2):
        with pytest.raises(WebContentFetchError) as excinfo:
            service.fetch_one(PDF_URL, session_root=SESSION_ROOT)
        assert "no extractable text" in str(excinfo.value)

    assert scraper.calls == [(PDF_URL, {}), (PDF_URL, {})], (
        "each single-URL read retries the recorded blank failure once"
    )


def test_batch_records_a_blank_extraction_as_a_failure():
    """Assembly records the reason instead of embedding an empty block."""
    scraper = FakeWebScraper(contents={PDF_URL: "   \n"})
    cache = FakeWebContentCache()

    bodies = _service(scraper, cache).fetch_many([PDF_URL], session_root=SESSION_ROOT)

    assert bodies == {
        PDF_URL: CachedWebContent.of_failure("the page yielded no extractable text")
    }
    assert scraper.calls == [(PDF_URL, {})]


def test_batch_refetches_a_cached_blank_body():
    """A stored blank body is a miss for assembly too, so it heals once."""
    scraper = FakeWebScraper(contents={PDF_URL: "alpha"})
    cache = FakeWebContentCache(entries={PDF_URL: CachedWebContent.of_body("")})

    bodies = _service(scraper, cache).fetch_many([PDF_URL], session_root=SESSION_ROOT)

    assert bodies == {PDF_URL: CachedWebContent.of_body("alpha")}
    assert scraper.calls == [(PDF_URL, {})]


def test_cache_write_failure_still_returns_the_fetched_body():
    error = WebContentCacheError("cannot persist", session_root=SESSION_ROOT)
    scraper = FakeWebScraper(contents={PDF_URL: "fresh body"})
    cache = FakeWebContentCache(merge_error=error)

    result = _service(scraper, cache).fetch_one(PDF_URL, session_root=SESSION_ROOT)

    assert result == "fresh body"


def test_absent_session_fetches_without_touching_the_session_map():
    scraper = FakeWebScraper(contents={PDF_URL: "fresh body"})
    cache = FakeWebContentCache()

    result = _service(scraper, cache).fetch_one(PDF_URL)

    assert result == "fresh body"
    assert scraper.calls == [(PDF_URL, {})]
    assert cache.load_calls == [None]
    assert cache.load_entries(SESSION_ROOT) == {}


def test_batch_loads_the_session_map_once():
    scraper = FakeWebScraper(contents={PDF_URL: "alpha", OTHER_URL: "beta"})
    cache = FakeWebContentCache()

    bodies = _service(scraper, cache).fetch_many(
        [PDF_URL, OTHER_URL], session_root=SESSION_ROOT
    )

    assert cache.load_calls == [SESSION_ROOT]
    assert bodies == {
        PDF_URL: CachedWebContent.of_body("alpha"),
        OTHER_URL: CachedWebContent.of_body("beta"),
    }
    assert cache.merge_calls == [
        (
            SESSION_ROOT,
            {
                PDF_URL: CachedWebContent.of_body("alpha"),
                OTHER_URL: CachedWebContent.of_body("beta"),
            },
        )
    ]


def test_batch_fetches_a_duplicate_url_once():
    scraper = FakeWebScraper(contents={PDF_URL: "alpha"})
    cache = FakeWebContentCache()

    bodies = _service(scraper, cache).fetch_many(
        [PDF_URL, PDF_URL], session_root=SESSION_ROOT
    )

    assert scraper.calls == [(PDF_URL, {})]
    assert bodies == {PDF_URL: CachedWebContent.of_body("alpha")}


def test_batch_states_a_failure_outcome_and_merges_every_outcome():
    """A failure is an outcome worth remembering, so it is returned and stored.

    Recording it is what stops the session paying for the same dead URL on every
    later turn, and the record keeps the reason so the payload can name it.
    """
    failure = TimeoutError("unreachable")
    scraper = FakeWebScraper(contents={OTHER_URL: "beta"}, failures={PDF_URL: failure})
    cache = FakeWebContentCache()

    bodies = _service(scraper, cache).fetch_many(
        [PDF_URL, OTHER_URL], session_root=SESSION_ROOT
    )

    assert bodies == {
        PDF_URL: CachedWebContent.of_failure("unreachable"),
        OTHER_URL: CachedWebContent.of_body("beta"),
    }
    assert cache.merge_calls == [
        (
            SESSION_ROOT,
            {
                PDF_URL: CachedWebContent.of_failure("unreachable"),
                OTHER_URL: CachedWebContent.of_body("beta"),
            },
        )
    ]


def test_batch_returns_a_cached_failure_record_verbatim():
    """A stored failure is an outcome, so the batch hands it back unchanged.

    The cache holds outcomes, not bodies, so a persisted failure must reach the
    caller as the record it was stored as. Reporting it as a body would abort
    assembly on the record's own contract, and dropping it would erase what the
    session already learned about that URL.
    """
    reason = "405 Client Error: Method Not Allowed"
    scraper = FakeWebScraper(contents={OTHER_URL: "beta"})
    cache = FakeWebContentCache(
        entries={
            PDF_URL: CachedWebContent.of_failure(reason),
            OTHER_URL: CachedWebContent.of_body("cached body"),
        }
    )

    bodies = _service(scraper, cache).fetch_many(
        [PDF_URL, OTHER_URL], session_root=SESSION_ROOT
    )

    assert bodies == {
        PDF_URL: CachedWebContent.of_failure(reason),
        OTHER_URL: CachedWebContent.of_body("cached body"),
    }
    assert scraper.calls == [], "a cached outcome must cost no network round trip"
    assert cache.merge_calls == [], "a cache hit must write nothing back"


def test_batch_never_caps_a_body():
    scraper = FakeWebScraper(contents={PDF_URL: TEN_LINE_BODY})
    cache = FakeWebContentCache()

    bodies = _service(scraper, cache, _BudgetConfig(3)).fetch_many(
        [PDF_URL], session_root=SESSION_ROOT
    )

    assert bodies == {PDF_URL: CachedWebContent.of_body(TEN_LINE_BODY)}


def test_batch_fetches_misses_concurrently():
    probe = _ConcurrencyProbeScraper({PDF_URL: "alpha", OTHER_URL: "beta"})
    cache = FakeWebContentCache()

    bodies = _service(probe, cache).fetch_many(
        [PDF_URL, OTHER_URL], session_root=SESSION_ROOT
    )

    assert bodies == {
        PDF_URL: CachedWebContent.of_body("alpha"),
        OTHER_URL: CachedWebContent.of_body("beta"),
    }, (
        "every uncached URL must resolve; a broken barrier means the fetches "
        "never overlapped"
    )
    assert probe.max_in_flight == 2, (
        "uncached URLs must be fetched concurrently, not one after another"
    )


def test_batch_records_the_failure_reason_at_debug(caplog):
    """A tolerated fetch failure records its reason at DEBUG, silent on console.

    The console runs at the default INFO level through a ``%(message)s`` handler,
    so a record at WARNING or above reaches the operator. A tolerated failure is
    reported in the payload instead, which keeps the console clean while a DEBUG
    run still shows why the resource disappeared.

    ``exc_info`` stays off too: at ``%(message)s`` the handler would print a full
    stack trace for a failure the coordinator deliberately tolerates.
    """
    failure = TimeoutError("405 Client Error: Method Not Allowed")
    scraper = FakeWebScraper(failures={PDF_URL: failure})
    cache = FakeWebContentCache()

    with caplog.at_level(
        logging.DEBUG,
        logger="teddy_executor.core.services.web_content_service",
    ):
        bodies = _service(scraper, cache).fetch_many(
            [PDF_URL], session_root=SESSION_ROOT
        )

    assert bodies == {
        PDF_URL: CachedWebContent.of_failure("405 Client Error: Method Not Allowed")
    }

    records = [
        record
        for record in caplog.records
        if record.name == "teddy_executor.core.services.web_content_service"
    ]
    assert len(records) == 1
    record = records[0]
    assert record.levelno == logging.DEBUG, (
        f"Expected DEBUG level, got {logging.getLevelName(record.levelno)}. "
        "WARNING or above would leak to stderr at the default INFO configuration."
    )
    assert record.exc_info is None, (
        "A tolerated fetch failure must not attach a traceback; the console "
        "renders it in full at the default INFO level."
    )
    message = record.getMessage()
    assert PDF_URL in message
    assert "405 Client Error" in message


def test_batch_costs_one_attempt_per_session_for_a_failed_url():
    """A second assembly in one session must not re-attempt a dead URL."""
    scraper = FakeWebScraper(failures={PDF_URL: TimeoutError("unreachable")})
    cache = FakeWebContentCache()
    service = _service(scraper, cache)

    first = service.fetch_many([PDF_URL], session_root=SESSION_ROOT)
    second = service.fetch_many([PDF_URL], session_root=SESSION_ROOT)

    expected = {PDF_URL: CachedWebContent.of_failure("unreachable")}
    assert first == expected
    assert second == expected
    assert scraper.calls == [(PDF_URL, {})], (
        "a recorded failure must be served from the session cache"
    )


def test_batch_falls_back_to_the_exception_type_name_for_a_blank_message():
    """A reasonless exception still yields a marker that states something."""
    scraper = FakeWebScraper(failures={PDF_URL: TimeoutError()})
    cache = FakeWebContentCache()

    bodies = _service(scraper, cache).fetch_many([PDF_URL], session_root=SESSION_ROOT)

    assert bodies == {PDF_URL: CachedWebContent.of_failure("TimeoutError")}


def test_absent_session_retries_a_failed_url_on_each_batch():
    """Without a session there is nowhere to record the outcome."""
    scraper = FakeWebScraper(failures={PDF_URL: TimeoutError("unreachable")})
    cache = FakeWebContentCache()
    service = _service(scraper, cache)

    service.fetch_many([PDF_URL])
    service.fetch_many([PDF_URL])

    assert scraper.calls == [(PDF_URL, {}), (PDF_URL, {})], (
        "no session root means no cache, so each assembly retries"
    )
    assert cache.merge_calls == [
        (None, {PDF_URL: CachedWebContent.of_failure("unreachable")}),
        (None, {PDF_URL: CachedWebContent.of_failure("unreachable")}),
    ]
