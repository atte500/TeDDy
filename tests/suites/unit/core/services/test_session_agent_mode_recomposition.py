"""Mode-aware recomposition: ``set_session_agent`` rewrites the prompt for the stored mode."""

from pathlib import Path

import pytest

from tests.harness.setup.mocking import spec_mock
from teddy_executor.core.domain.models.exceptions import (
    StoredModeUnavailableError,
    TeddyError,
)
from teddy_executor.core.ports.inbound.init import IInitUseCase
from teddy_executor.core.ports.outbound.config_service import IConfigService
from teddy_executor.core.ports.outbound.file_system_manager import IFileSystemManager
from teddy_executor.core.ports.outbound.prompt_manager import IPromptManager
from teddy_executor.core.ports.outbound.session_repository import ISessionRepository
from teddy_executor.core.ports.outbound.time_service import ITimeService
from teddy_executor.core.services.prompt_manager import PromptManager
from teddy_executor.core.services.session_service import SessionService

_SESSION_NAME = "mode-switch"
_SESSION_ROOT = f".teddy/sessions/{_SESSION_NAME}"
_LATEST_TURN = f"{_SESSION_ROOT}/02"
_CANONICAL_PROMPT = ".teddy/prompts/developer.md"
_SESSION_PROMPT = f"{_SESSION_ROOT}/developer.md"

_MRP_TEMPLATE = (
    "# Protocol\n"
    "Enabled actions: {{ actions | length }}\n"
    '{% if "READ" in actions %}\n'
    "### `READ`\n"
    "{% endif %}\n"
    '{% if "EDIT" in actions %}\n'
    "### `EDIT`\n"
    "{% endif %}\n"
)


def _write_template_root(tmp_path: Path) -> Path:
    root = tmp_path / "teddy_executor_resources"
    root.mkdir()
    (root / "MRP.md.j2").write_text(_MRP_TEMPLATE, encoding="utf-8")
    return root


def _build_service(fsm, repo, prompt_manager, config) -> SessionService:
    return SessionService(
        file_system_manager=fsm,
        repository=repo,
        time_service=spec_mock(ITimeService),
        prompt_manager=prompt_manager,
        init_service=spec_mock(IInitUseCase),
        config_service=config,
    )


def _arrange_agent_switch(meta):
    fsm = spec_mock(IFileSystemManager)
    repo = spec_mock(ISessionRepository)
    prompts = spec_mock(IPromptManager)
    config = spec_mock(IConfigService)
    config.get_setting.side_effect = lambda key, default=None: default

    repo.get_latest_turn.return_value = _LATEST_TURN
    repo.load_meta.return_value = meta
    fsm.path_exists.side_effect = lambda p: (
        p
        in {
            ".teddy/prompts",
            ".teddy/prompts/Developer.xml",
        }
    )
    fsm.list_directory.side_effect = lambda d: {
        ".teddy/prompts": ["Developer.xml"],
        _SESSION_ROOT: ["pathfinder.xml"],
    }.get(d, [])
    fsm.read_file.side_effect = lambda p: {
        ".teddy/prompts/Developer.xml": "<prompt>developer content</prompt>",
    }.get(p, "")
    prompts.fetch_system_prompt.return_value = "COMPOSED PROMPT"

    service = _build_service(fsm, repo, prompts, config)
    return service, repo, prompts, config, fsm


def test_set_session_agent_recomposes_with_the_stored_mode_allow_list():
    service, repo, prompts, _, _ = _arrange_agent_switch(
        {"agent_name": "pathfinder", "turn_id": "02", "mode": "read"}
    )

    service.set_session_agent(_SESSION_NAME, "developer")

    call = prompts.fetch_system_prompt.call_args
    assert call.kwargs["allowed_actions"] == frozenset({"READ", "RESEARCH"})
    assert call.kwargs["force_recompose"] is True
    repo.save_meta.assert_called_once_with(
        f"{_LATEST_TURN}/meta.yaml",
        {"agent_name": "Developer", "turn_id": "02", "mode": "read"},
    )


def test_set_session_agent_omits_allowed_actions_for_the_unrestricted_mode():
    service, _, prompts, _, _ = _arrange_agent_switch(
        {"agent_name": "pathfinder", "turn_id": "02"}
    )

    service.set_session_agent(_SESSION_NAME, "developer")

    call = prompts.fetch_system_prompt.call_args
    assert "allowed_actions" not in call.kwargs
    assert call.kwargs["force_recompose"] is True


def test_set_session_agent_applies_the_configured_default_mode():
    service, _, prompts, config, _ = _arrange_agent_switch(
        {"agent_name": "pathfinder", "turn_id": "02"}
    )
    config.get_setting.side_effect = lambda key, default=None: {
        "default_mode": "read",
    }.get(key, default)

    service.set_session_agent(_SESSION_NAME, "developer")

    call = prompts.fetch_system_prompt.call_args
    assert call.kwargs["allowed_actions"] == frozenset({"READ", "RESEARCH"})
    assert call.kwargs["force_recompose"] is True


def test_set_session_agent_rejects_a_stored_mode_removed_from_config():
    service, repo, prompts, _, fsm = _arrange_agent_switch(
        {"agent_name": "pathfinder", "turn_id": "02", "mode": "review"}
    )

    with pytest.raises(StoredModeUnavailableError) as exc_info:
        service.set_session_agent(_SESSION_NAME, "developer")

    assert isinstance(exc_info.value, TeddyError)
    assert "review" in str(exc_info.value)
    repo.save_meta.assert_not_called()
    prompts.fetch_system_prompt.assert_not_called()
    fsm.write_file.assert_not_called()


def test_set_session_agent_rewrites_the_session_root_prompt_for_the_stored_mode(
    tmp_path, mock_user_interactor
):
    fsm = spec_mock(IFileSystemManager)
    repo = spec_mock(ISessionRepository)
    config = spec_mock(IConfigService)
    config.get_setting.side_effect = lambda key, default=None: default

    repo.get_latest_turn.return_value = _LATEST_TURN
    repo.load_meta.return_value = {
        "agent_name": "pathfinder",
        "turn_id": "02",
        "mode": "read",
    }
    fsm.path_exists.side_effect = lambda p: (
        p
        in {
            ".teddy/prompts",
            _CANONICAL_PROMPT,
            _SESSION_ROOT,
            _SESSION_PROMPT,
        }
    )
    fsm.list_directory.side_effect = lambda d: {
        ".teddy/prompts": ["developer.md"],
        _SESSION_ROOT: ["developer.md"],
    }.get(d, [])
    fsm.read_file.side_effect = lambda p: {
        _CANONICAL_PROMPT: "<agent>developer body</agent>",
        _SESSION_PROMPT: "<agent>stale unrestricted prompt</agent>",
    }.get(p, "")

    prompt_manager = PromptManager(
        file_system_manager=fsm,
        user_interactor=mock_user_interactor,
        mrp_resource_root=_write_template_root(tmp_path),
    )
    service = _build_service(fsm, repo, prompt_manager, config)

    service.set_session_agent(_SESSION_NAME, "developer")

    expected = (
        "<agent>developer body</agent>\n\n---\n\n"
        "# Protocol\nEnabled actions: 2\n### `READ`\n"
    )
    written_prompts = [
        call.args[1]
        for call in fsm.write_file.call_args_list
        if call.args and call.args[0] == _SESSION_PROMPT
    ]
    assert written_prompts
    assert written_prompts[-1] == expected
    assert all("stale" not in value for value in written_prompts)
