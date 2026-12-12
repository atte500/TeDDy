"""A READ on a URL the session already failed on raises the reason, no refetch.

``fetch_one`` raises ``WebContentFetchError`` for a recorded failure, and the
factory lets that failure propagate so the dispatcher reports it honestly.
"""

import pytest

from teddy_executor.core.domain.models import CachedWebContent
from teddy_executor.core.domain.models.action_ports import ActionPorts
from teddy_executor.core.domain.models.exceptions import WebContentFetchError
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


def test_a_read_on_a_recorded_failure_raises_the_reason_without_a_fetch():
    """The agent reads why the resource is unavailable, not a contract breach.

    The recorded reason is the only explanation that reaches the model, so the
    READ must raise it, and the session must not pay for the same dead URL
    twice.
    """
    scraper = FakeWebScraper(contents={FAILING_URL: "fresh body"})
    cache = FakeWebContentCache(
        entries={FAILING_URL: CachedWebContent.of_failure(REASON)}
    )

    with pytest.raises(WebContentFetchError) as excinfo:
        _build_read_action(scraper, cache).execute(path=FAILING_URL)

    assert str(excinfo.value) == REASON
    assert scraper.calls == [], "a recorded failure must not be re-attempted"
