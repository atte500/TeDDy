"""A READ on a URL the session already failed on retries once and heals.

``fetch_one`` re-attempts a recorded failure exactly once, so a transient
failure heals into a fetched body. A retry that fails again raises the fresh
reason, which the factory lets propagate so the dispatcher reports it honestly.
"""

from teddy_executor.core.domain.models import CachedWebContent
from teddy_executor.core.domain.models.action_ports import ActionPorts
from teddy_executor.core.services.action_factory import ActionFactory
from teddy_executor.core.services.web_content_service import WebContentService
from tests.harness.setup.fake_web_content_cache import FakeWebContentCache
from tests.harness.setup.fake_web_scraper import FakeWebScraper

FAILING_URL = "https://example.com/mcp"
SESSION_ROOT = ".teddy/sessions/demo/first"
REASON = "405 Client Error: Method Not Allowed"


def _build_read_action(scraper, cache):
    """A READ action bound to the real coordinator over the injected doubles."""
    ports = ActionPorts(
        shell_executor=None,
        file_system_manager=None,
        user_interactor=None,
        web_searcher=None,
    )
    factory = ActionFactory(
        ports=ports,
        web_content_service=WebContentService(web_scraper=scraper, cache=cache),
    )
    return factory.create_action(
        "READ", {"path": FAILING_URL}, session_root=SESSION_ROOT
    )


def test_a_read_on_a_recorded_failure_retries_once_and_heals():
    """An explicit re-READ of a previously dead URL makes one fresh attempt.

    A failure may be transient, so the READ retries once and returns the fetched
    body, replacing the recorded failure in the session cache instead of raising
    a stale cause forever.
    """
    scraper = FakeWebScraper(contents={FAILING_URL: "fresh body"})
    cache = FakeWebContentCache(
        entries={FAILING_URL: CachedWebContent.of_failure(REASON)}
    )

    result = _build_read_action(scraper, cache).execute(path=FAILING_URL)

    assert result == "fresh body"
    assert scraper.calls == [(FAILING_URL, {})], "a recorded failure is retried once"
    assert cache.merge_calls == [
        (SESSION_ROOT, {FAILING_URL: CachedWebContent.of_body("fresh body")})
    ]
