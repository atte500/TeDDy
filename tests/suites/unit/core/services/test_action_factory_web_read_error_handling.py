"""Contract test for WebReadAction fetch-failure propagation.

A READ on a URL that cannot be fetched must surface the failure as a raised
``WebContentFetchError`` so ``ActionDispatcher`` records an honest FAILURE and
the reason reaches the report, instead of a success-shaped error sentence.
"""

import pytest

from tests.harness.setup.mocking import register_mock
from teddy_executor.core.domain.models.action_ports import ActionPorts
from teddy_executor.core.domain.models.exceptions import WebContentFetchError
from teddy_executor.core.ports.outbound.config_service import IConfigService
from teddy_executor.core.ports.outbound.file_system_manager import IFileSystemManager
from teddy_executor.core.ports.outbound.shell_executor import IShellExecutor
from teddy_executor.core.ports.outbound.user_interactor import IUserInteractor
from teddy_executor.core.ports.outbound.web_scraper import WebScraper
from teddy_executor.core.ports.outbound.web_searcher import IWebSearcher
from teddy_executor.core.services.action_factory import ActionFactory
from teddy_executor.core.services.web_content_service import WebContentService
from tests.harness.setup.fake_web_content_cache import FakeWebContentCache


class _MockContainer:
    """Minimal container that stores registered instances for register_mock."""

    def __init__(self):
        self._registry: dict = {}

    def register(self, port_type, instance) -> None:
        self._registry[port_type] = instance


@pytest.fixture
def container():
    """Return a dummy container that satisfies register_mock's signature."""
    return _MockContainer()


def test_web_read_action_propagates_scraper_failure(container: _MockContainer):
    """
    GIVEN a WebReadAction created via ActionFactory with a scraper that raises
    WHEN its execute method is called
    THEN the fetch failure propagates as a WebContentFetchError naming the reason,
    so the dispatcher records an honest FAILURE instead of a success-shaped string.
    """
    mock_scraper = register_mock(container, WebScraper)
    mock_scraper.fetch_outcome.side_effect = RuntimeError("Simulated fetch failure")

    mock_config = register_mock(container, IConfigService)
    mock_config.get_setting.return_value = None

    ports = ActionPorts(
        shell_executor=register_mock(container, IShellExecutor),
        file_system_manager=register_mock(container, IFileSystemManager),
        user_interactor=register_mock(container, IUserInteractor),
        web_searcher=register_mock(container, IWebSearcher),
        config_service=mock_config,
    )

    factory = ActionFactory(
        ports,
        web_content_service=WebContentService(
            web_scraper=mock_scraper, cache=FakeWebContentCache()
        ),
    )
    action = factory.create_action("read", {"path": "http://example.com/403"})

    with pytest.raises(WebContentFetchError) as excinfo:
        action.execute(path="http://example.com/403")

    assert "Simulated fetch failure" in str(excinfo.value)
