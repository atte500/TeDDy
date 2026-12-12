"""A URL READ that cannot fetch reports FAILURE carrying the reason.

The factory lets a fetch failure propagate, so the dispatcher records an honest
FAILURE whose details state the reason, instead of a SUCCESS carrying an error
sentence that hides the failure.
"""

from teddy_executor.core.domain.models import ActionData, ActionStatus
from teddy_executor.core.domain.models.action_ports import ActionPorts
from teddy_executor.core.services.action_dispatcher import ActionDispatcher
from teddy_executor.core.services.action_factory import ActionFactory
from teddy_executor.core.services.web_content_service import WebContentService
from tests.harness.setup.fake_web_content_cache import FakeWebContentCache
from tests.harness.setup.fake_web_scraper import FakeWebScraper

URL = "https://example.com/unreachable"
REASON = "the server returned 503"


def _dispatcher(mock_fs, scraper: FakeWebScraper) -> ActionDispatcher:
    """A dispatcher over the real factory and coordinator with fake transport."""
    ports = ActionPorts(
        shell_executor=None,
        file_system_manager=mock_fs,
        user_interactor=None,
        web_searcher=None,
    )
    factory = ActionFactory(
        ports=ports,
        web_content_service=WebContentService(
            web_scraper=scraper, cache=FakeWebContentCache()
        ),
    )
    return ActionDispatcher(action_factory=factory, file_system_manager=mock_fs)


def test_url_read_fetch_failure_reports_failure_with_reason(mock_fs):
    """
    Given a READ of a URL whose fetch fails,
    When it is dispatched,
    Then it reports FAILURE and its details state the fetch reason.
    """
    scraper = FakeWebScraper(failures={URL: RuntimeError(REASON)})
    dispatcher = _dispatcher(mock_fs, scraper)

    log = dispatcher.dispatch_and_execute(
        ActionData(type="READ", params={"resource": URL})
    )

    assert log.status == ActionStatus.FAILURE
    assert REASON in str(log.details)
