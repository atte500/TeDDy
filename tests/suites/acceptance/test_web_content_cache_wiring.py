"""Tracer-bullet acceptance tests for the session content cache wiring.

Context assembly is driven through ``IGetContextUseCase`` as resolved from the
real composition root, so the adapter, the coordinator, and the service graph
they join are exercised end to end instead of hand-constructed. The scraper and
cache fakes are registered as instances on that container because a fixture
hands back an unscripted double and neither fake exposes a scripting method.
"""

from teddy_executor.core.domain.models import CachedWebContent
from teddy_executor.core.ports.inbound.get_context_use_case import IGetContextUseCase
from teddy_executor.core.ports.outbound import IWebContentCache, IWebScraper
from tests.harness.setup.fake_web_content_cache import FakeWebContentCache
from tests.harness.setup.fake_web_scraper import FakeWebScraper

PDF_URL = "https://example.com/report.pdf"
SESSION_ROOT = ".teddy/sessions/demo/first"
FETCHED_BODY = "alpha body"
CACHED_BODY = "beta body"
FAILURE_REASON = "405 Client Error: Method Not Allowed"


def _assemble(container, url: str, session_root: str):
    return container.resolve(IGetContextUseCase).get_context(
        context_files={"Resources": [url]},
        include_tokens=False,
        session_root=session_root,
    )


def test_assembly_fetches_verbatim_and_merges_the_body(
    container,
    mock_fs,
    mock_tree_gen,
    mock_inspector,
    mock_config,
):
    scraper = FakeWebScraper(contents={PDF_URL: FETCHED_BODY})
    cache = FakeWebContentCache()
    container.register(IWebScraper, instance=scraper)
    container.register(IWebContentCache, instance=cache)

    context = _assemble(container, PDF_URL, SESSION_ROOT)

    assert FETCHED_BODY in context.content, (
        "the fetched body must render in the assembled payload"
    )
    assert scraper.calls == [(PDF_URL, {})], (
        "assembly must fetch the body through the scraper, verbatim"
    )
    assert cache.load_calls == [SESSION_ROOT], (
        "assembly must load the session map once, keyed by the session root"
    )
    assert cache.merge_calls == [
        (SESSION_ROOT, {PDF_URL: CachedWebContent.of_body(FETCHED_BODY)})
    ], "the successful body must be merged back in one batch"


def test_assembly_serves_a_cached_body_without_a_fetch(
    container,
    mock_fs,
    mock_tree_gen,
    mock_inspector,
    mock_config,
):
    scraper = FakeWebScraper(contents={PDF_URL: FETCHED_BODY})
    cache = FakeWebContentCache(
        entries={PDF_URL: CachedWebContent.of_body(CACHED_BODY)}
    )
    container.register(IWebScraper, instance=scraper)
    container.register(IWebContentCache, instance=cache)

    context = _assemble(container, PDF_URL, SESSION_ROOT)

    assert CACHED_BODY in context.content, (
        "a cached URL must render from the session map"
    )
    assert FETCHED_BODY not in context.content, "a cached URL must not be refetched"
    assert scraper.calls == [], "a cached URL must cost no network round trip"
    assert cache.merge_calls == [], "a cache hit must write nothing back"


def test_a_failed_fetch_renders_the_reason_and_is_not_retried(
    container,
    mock_fs,
    mock_tree_gen,
    mock_inspector,
    mock_config,
):
    """A failed fetch states why in the payload and costs one attempt per session.

    The outcome is the cache's value, so the second assembly must serve it back
    instead of paying for the same dead URL again. The payload is the only
    surface that explains the gap, so both turns must name the cause rather than
    report a missing file.
    """
    scraper = FakeWebScraper(failures={PDF_URL: TimeoutError("unreachable")})
    cache = FakeWebContentCache()
    container.register(IWebScraper, instance=scraper)
    container.register(IWebContentCache, instance=cache)

    first = _assemble(container, PDF_URL, SESSION_ROOT)
    second = _assemble(container, PDF_URL, SESSION_ROOT)

    for context in (first, second):
        assert "--- FETCH FAILED: unreachable ---" in context.content, (
            "a failed fetch must render the recorded reason"
        )
        assert "--- FILE NOT FOUND ---" not in context.content, (
            "a rejected fetch is not a missing file"
        )
    assert cache.load_calls == [SESSION_ROOT, SESSION_ROOT], (
        "each assembly must consult the session map"
    )
    assert scraper.calls == [(PDF_URL, {})], (
        "a recorded failure must not be re-attempted in the same session"
    )
    assert cache.merge_calls == [
        (SESSION_ROOT, {PDF_URL: CachedWebContent.of_failure("unreachable")})
    ], "the failure outcome must be persisted once"


def test_a_cached_failure_renders_the_recorded_reason_without_a_fetch(
    container,
    mock_fs,
    mock_tree_gen,
    mock_inspector,
    mock_config,
):
    """A persisted failure outcome states why, in place of the missing marker.

    ``WebContentCacheAdapter`` decodes ``{"failure": ...}`` into a failure
    record, so assembly renders the reason the session recorded. The payload is
    the only surface that explains the gap, so it must name the cause rather than
    report a missing file.
    """
    scraper = FakeWebScraper(contents={PDF_URL: FETCHED_BODY})
    cache = FakeWebContentCache(
        entries={PDF_URL: CachedWebContent.of_failure(FAILURE_REASON)}
    )
    container.register(IWebScraper, instance=scraper)
    container.register(IWebContentCache, instance=cache)

    context = _assemble(container, PDF_URL, SESSION_ROOT)

    assert f"--- FETCH FAILED: {FAILURE_REASON} ---" in context.content, (
        "a cached failure must render the recorded reason"
    )
    assert "--- FILE NOT FOUND ---" not in context.content, (
        "a rejected fetch is not a missing file"
    )
    assert scraper.calls == [], "a cached failure must cost no network round trip"
    assert cache.merge_calls == [], "a cache hit must write nothing back"
