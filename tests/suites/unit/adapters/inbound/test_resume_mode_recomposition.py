"""Resume --mode rewrites the session-root prompt via the persona-switch seam."""

from unittest.mock import Mock

from teddy_executor.adapters.inbound import session_cli_handlers as handlers
from teddy_executor.core.ports.outbound.config_service import IConfigService
from teddy_executor.core.ports.outbound.session_manager import ISessionManager
from teddy_executor.core.ports.outbound.session_repository import ISessionRepository


class _StubContainer:
    """Service locator stub mapping each requested port to one test double."""

    def __init__(self, services: dict) -> None:
        self._services = services

    def resolve(self, service_type, **kwargs):
        return self._services[service_type]


def _stub_resume_boundaries(monkeypatch) -> None:
    monkeypatch.setattr(
        handlers, "_start_background_update_check", lambda *args, **kwargs: None
    )
    monkeypatch.setattr(handlers, "_run_startup_preamble", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        handlers, "_sync_and_display_session_meta", lambda *args, **kwargs: None
    )
    monkeypatch.setattr(
        handlers, "_orchestrate_session_loop", lambda *args, **kwargs: None
    )
    monkeypatch.setattr(
        handlers,
        "_resolve_session_name",
        lambda container, path=None: "test-session",
    )


def _arrange(monkeypatch):
    _stub_resume_boundaries(monkeypatch)
    session_manager = Mock(spec=ISessionManager)
    repository = Mock(spec=ISessionRepository)
    config = Mock(spec=IConfigService)
    config.get_setting.side_effect = lambda key, default=None: default
    latest_turn = ".teddy/sessions/test-session/02"
    meta = {"turn_id": "02", "agent_name": "developer", "mode": "read"}
    session_manager.get_latest_turn.return_value = latest_turn
    repository.load_meta.return_value = meta
    container = _StubContainer(
        {
            ISessionManager: session_manager,
            ISessionRepository: repository,
            IConfigService: config,
        }
    )
    return container, session_manager, repository, meta


def test_resume_with_mode_only_recomposes_the_existing_agent_prompt(monkeypatch):
    container, session_manager, _, meta = _arrange(monkeypatch)

    handlers.handle_resume_session(
        container=container,
        path=None,
        mode="edit",
        require_approval=False,
        no_copy=True,
    )

    assert meta["mode"] == "edit"
    session_manager.set_session_agent.assert_called_once_with(
        "test-session", "developer"
    )


def test_resume_with_agent_and_mode_switches_the_agent_once(monkeypatch):
    container, session_manager, _, meta = _arrange(monkeypatch)

    handlers.handle_resume_session(
        container=container,
        path=None,
        mode="edit",
        agent="developer",
        require_approval=False,
        no_copy=True,
    )

    assert meta["mode"] == "edit"
    session_manager.set_session_agent.assert_called_once_with(
        "test-session", "developer"
    )


def test_resume_without_mode_or_agent_leaves_meta_and_prompt_untouched(monkeypatch):
    container, session_manager, repository, meta = _arrange(monkeypatch)

    handlers.handle_resume_session(
        container=container,
        path=None,
        require_approval=False,
        no_copy=True,
    )

    assert meta["mode"] == "read"
    session_manager.set_session_agent.assert_not_called()
    repository.save_meta.assert_not_called()
