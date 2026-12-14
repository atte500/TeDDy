"""
Regression test: Resume should update meta.yaml with model overrides.
"""

from unittest.mock import MagicMock  # noqa: TID251

from teddy_executor.core.ports.outbound.session_manager import ISessionManager
from teddy_executor.core.ports.outbound.session_repository import ISessionRepository
from teddy_executor.core.ports.outbound.file_system_manager import IFileSystemManager
from teddy_executor.core.ports.outbound.llm_client import ILlmClient
from teddy_executor.core.ports.outbound.config_service import IConfigService


class TestResumeMetadataUpdate:
    """Verifies that handle_resume_session updates meta.yaml with overrides."""

    def _create_mock_container(self) -> MagicMock:
        """Creates a minimal container mock with required services."""
        container = MagicMock()

        mock_repo = MagicMock(spec=ISessionRepository)
        mock_session_manager = MagicMock(spec=ISessionManager)
        mock_fs = MagicMock(spec=IFileSystemManager)
        mock_config = MagicMock()
        mock_llm = MagicMock()
        mock_llm.validate_config.return_value = []
        mock_prompt = MagicMock()
        mock_interactor = MagicMock()
        mock_planning = MagicMock()
        mock_orchestrator = MagicMock()
        mock_lifecycle = MagicMock()
        mock_loop_guard = MagicMock()
        mock_context = MagicMock()
        mock_init = MagicMock()
        mock_formatter = MagicMock()

        # Default config: get_setting returns "unknown" for unconfigured keys
        mock_config.get_setting.side_effect = lambda key, default="unknown": default
        # Default: get_latest_session_name raises ValueError (no path provided)
        mock_session_manager.get_latest_session_name.side_effect = ValueError(
            "No path provided"
        )
        # Default: get_cumulative_cost returns 0.0
        mock_session_manager.get_cumulative_cost.return_value = 0.0
        # Default: get_config_path returns a placeholder
        mock_config.get_config_path.return_value = ".teddy/config.yaml"

        # Wire up the container to resolve these as needed
        container.resolve.side_effect = lambda cls, **kw: {
            ISessionManager: mock_session_manager,
            ISessionRepository: mock_repo,
            IFileSystemManager: mock_fs,
            ILlmClient: mock_llm,
            IConfigService: mock_config,
        }.get(cls, MagicMock())

        # Also store mocks for assertions
        container._mocks = {
            "repo": mock_repo,
            "session_manager": mock_session_manager,
            "fs": mock_fs,
            "config": mock_config,
            "llm": mock_llm,
            "prompt": mock_prompt,
            "interactor": mock_interactor,
            "planning": mock_planning,
            "orchestrator": mock_orchestrator,
            "lifecycle": mock_lifecycle,
            "loop_guard": mock_loop_guard,
            "context": mock_context,
            "init": mock_init,
            "formatter": mock_formatter,
        }

        return container

    def test_resume_with_model_override_updates_meta(self):
        """When --model is provided to resume, meta.yaml should be updated."""
        from teddy_executor.adapters.inbound.session_cli_handlers import (
            handle_resume_session,
        )

        container = self._create_mock_container()
        mocks = container._mocks
        repo: MagicMock = mocks["repo"]

        # Configure mock: existing meta.yaml has old model
        repo.load_meta.return_value = {
            "model": "old-model",
            "agent_name": "developer",
            "cumulative_cost": 0.05,
        }
        mocks[
            "session_manager"
        ].get_latest_turn.return_value = (
            ".teddy/sessions/20250101_120000-test-session/01"
        )
        mocks[
            "session_manager"
        ].resolve_session_from_path.return_value = "20250101_120000-test-session"
        mocks["session_manager"].get_cumulative_cost.return_value = 0.05

        # Patch the internal loop to be a no-op
        from teddy_executor.adapters.inbound import session_cli_handlers as handlers

        original_loop = handlers._orchestrate_session_loop
        handlers._orchestrate_session_loop = MagicMock()

        try:
            handle_resume_session(
                container=container,
                path="test-session",
                require_approval=False,
                no_copy=True,
                model="new-model",
            )

            # Assert that save_meta was called with updated model
            repo.save_meta.assert_called_once()
            call_args = repo.save_meta.call_args
            saved_data = call_args[0][1] if len(call_args[0]) > 1 else call_args[1]
            assert saved_data.get("model") == "new-model", (
                f"Expected model 'new-model' but got {saved_data.get('model')}"
            )
            assert saved_data.get("agent_name") == "developer"
            assert saved_data.get("cumulative_cost") == 0.05
        finally:
            handlers._orchestrate_session_loop = original_loop

    def test_resume_without_overrides_preserves_meta(self):
        """When resume is called without model overrides, meta.yaml should be unchanged."""
        from teddy_executor.adapters.inbound.session_cli_handlers import (
            handle_resume_session,
        )

        container = self._create_mock_container()
        mocks = container._mocks
        repo: MagicMock = mocks["repo"]

        repo.load_meta.return_value = {
            "model": "preserved-model",
            "agent_name": "developer",
            "cumulative_cost": 0.1,
        }
        mocks[
            "session_manager"
        ].get_latest_turn.return_value = (
            ".teddy/sessions/20250101_120000-test-session/01"
        )
        mocks[
            "session_manager"
        ].resolve_session_from_path.return_value = "20250101_120000-test-session"
        mocks["session_manager"].get_cumulative_cost.return_value = 0.1

        from teddy_executor.adapters.inbound import session_cli_handlers as handlers

        original_loop = handlers._orchestrate_session_loop
        handlers._orchestrate_session_loop = MagicMock()

        try:
            handle_resume_session(
                container=container,
                path="test-session",
                require_approval=False,
                no_copy=True,
                model=None,
            )

            # The config model is "unknown" and no actual_model is present, so
            # no field changes and meta.yaml must stay untouched.
            repo.save_meta.assert_not_called()
        finally:
            handlers._orchestrate_session_loop = original_loop

    def test_resume_with_model_override_records_model_override(self):
        """A resume --model records model_override as the resolution input."""
        from teddy_executor.adapters.inbound.session_cli_handlers import (
            handle_resume_session,
        )

        container = self._create_mock_container()
        mocks = container._mocks
        repo: MagicMock = mocks["repo"]
        repo.load_meta.return_value = {
            "model": "old-model",
            "agent_name": "developer",
            "cumulative_cost": 0.05,
        }
        mocks[
            "session_manager"
        ].get_latest_turn.return_value = (
            ".teddy/sessions/20250101_120000-test-session/01"
        )
        mocks[
            "session_manager"
        ].resolve_session_from_path.return_value = "20250101_120000-test-session"

        from teddy_executor.adapters.inbound import session_cli_handlers as handlers

        original_loop = handlers._orchestrate_session_loop
        handlers._orchestrate_session_loop = MagicMock()

        try:
            handle_resume_session(
                container=container,
                path="test-session",
                require_approval=False,
                no_copy=True,
                model="new-model",
            )

            call_args = repo.save_meta.call_args
            saved_data = call_args[0][1] if len(call_args[0]) > 1 else call_args[1]
            assert saved_data.get("model_override") == "new-model", (
                f"Expected model_override 'new-model' but got "
                f"{saved_data.get('model_override')}"
            )
        finally:
            handlers._orchestrate_session_loop = original_loop

    def test_resume_without_flag_does_not_stamp_the_config_model(self):
        """A resume without --model leaves the per-turn model untouched.

        The persona model recorded as the per-turn effective value must not be
        overwritten by a configuration-derived model, because resolution reads
        ``model_override`` and the persona re-resolves every turn.
        """
        from teddy_executor.adapters.inbound.session_cli_handlers import (
            handle_resume_session,
        )

        container = self._create_mock_container()
        mocks = container._mocks
        repo: MagicMock = mocks["repo"]
        mocks["config"].get_setting.side_effect = lambda key, default=None: {
            "llm.model": "gpt-4o",
            "agents": {},
            "llm.api_key": "sk-test",  # pragma: allowlist secret
        }.get(key, default)
        repo.load_meta.return_value = {
            "model": "persona/model",
            "agent_name": "developer",
            "cumulative_cost": 0.0,
        }
        mocks[
            "session_manager"
        ].get_latest_turn.return_value = (
            ".teddy/sessions/20250101_120000-test-session/01"
        )
        mocks[
            "session_manager"
        ].resolve_session_from_path.return_value = "20250101_120000-test-session"

        from teddy_executor.adapters.inbound import session_cli_handlers as handlers

        original_loop = handlers._orchestrate_session_loop
        handlers._orchestrate_session_loop = MagicMock()

        try:
            handle_resume_session(
                container=container,
                path="test-session",
                require_approval=False,
                no_copy=True,
                model=None,
            )

            repo.save_meta.assert_not_called()
        finally:
            handlers._orchestrate_session_loop = original_loop

    def test_resume_clears_the_image_rejection_record(self):
        """Resume clears the recorded image rejections so images re-evaluate.

        A provider may gain image capability, or the model may be switched
        between sittings, so the record is session-scoped: resume drops it and
        re-probes at the cost of one confirmation instead of staying sticky.
        """
        from teddy_executor.adapters.inbound.session_cli_handlers import (
            handle_resume_session,
        )

        container = self._create_mock_container()
        mocks = container._mocks
        repo: MagicMock = mocks["repo"]
        repo.load_meta.return_value = {
            "model": "vision-less-model",
            "agent_name": "developer",
            "cumulative_cost": 0.05,
            "images_unsupported": {"vision-less-model": ["sha256:abc"]},
        }
        mocks[
            "session_manager"
        ].get_latest_turn.return_value = (
            ".teddy/sessions/20250101_120000-test-session/01"
        )
        mocks[
            "session_manager"
        ].resolve_session_from_path.return_value = "20250101_120000-test-session"

        from teddy_executor.adapters.inbound import session_cli_handlers as handlers

        original_loop = handlers._orchestrate_session_loop
        handlers._orchestrate_session_loop = MagicMock()

        try:
            handle_resume_session(
                container=container,
                path="test-session",
                require_approval=False,
                no_copy=True,
            )

            # A present record must flip the save guard so the clear lands on disk.
            repo.save_meta.assert_called_once()
            call_args = repo.save_meta.call_args
            saved_data = call_args[0][1] if len(call_args[0]) > 1 else call_args[1]
            assert "images_unsupported" not in saved_data, (
                "resume must clear the image-rejection record so the image is "
                f"re-evaluated, but saved {saved_data.get('images_unsupported')}"
            )
            assert saved_data.get("cumulative_cost") == 0.05
        finally:
            handlers._orchestrate_session_loop = original_loop

    def test_resume_banner_shows_the_persisted_model_override(self, capsys):
        """The resume banner resolves the session's persisted model_override.

        The planner resolves ``resolve_effective_model(meta["model_override"],
        persona, llm.model)`` for the resumed turn, so the banner must show the
        same model instead of the configured one.
        """
        from teddy_executor.adapters.inbound.session_cli_handlers import (
            handle_resume_session,
        )

        container = self._create_mock_container()
        mocks = container._mocks
        repo: MagicMock = mocks["repo"]
        mocks["config"].get_setting.side_effect = lambda key, default=None: {
            "llm.model": "openrouter/deepseek/deepseek-v4.1-flash-1017",
            "agents": {},
            "llm.api_key": "sk-test",  # pragma: allowlist secret
        }.get(key, default)
        repo.load_meta.return_value = {
            "model": "openrouter/deepseek/deepseek-chat-v3.1",
            "model_override": "openrouter/deepseek/deepseek-chat-v3.1",
            "agent_name": "pathfinder",
            "cumulative_cost": 0.0,
        }
        mocks[
            "session_manager"
        ].get_latest_turn.return_value = (
            ".teddy/sessions/20250101_120000-test-session/01"
        )
        mocks[
            "session_manager"
        ].resolve_session_from_path.return_value = "20250101_120000-test-session"

        from teddy_executor.adapters.inbound import session_cli_handlers as handlers

        original_loop = handlers._orchestrate_session_loop
        handlers._orchestrate_session_loop = MagicMock()

        try:
            handle_resume_session(
                container=container,
                path="test-session",
                require_approval=False,
                no_copy=True,
                model=None,
            )
        finally:
            handlers._orchestrate_session_loop = original_loop

        err = capsys.readouterr().err
        model_line = next(
            (ln for ln in err.splitlines() if ln.startswith("Model:")), ""
        )
        assert model_line == "Model: openrouter/deepseek/deepseek-chat-v3.1", (
            "The resume banner must show the session's persisted "
            f"model_override, got: {model_line!r}"
        )

    def test_resume_banner_shows_the_flagged_model_over_the_override(self, capsys):
        """An explicit --model flag wins in the resume banner, as in resolution."""
        from teddy_executor.adapters.inbound.session_cli_handlers import (
            handle_resume_session,
        )

        container = self._create_mock_container()
        mocks = container._mocks
        repo: MagicMock = mocks["repo"]
        mocks["config"].get_setting.side_effect = lambda key, default=None: {
            "llm.model": "openrouter/deepseek/deepseek-v4.1-flash-1017",
            "agents": {},
            "llm.api_key": "sk-test",  # pragma: allowlist secret
        }.get(key, default)
        repo.load_meta.return_value = {
            "model": "openrouter/deepseek/deepseek-chat-v3.1",
            "model_override": "openrouter/deepseek/deepseek-chat-v3.1",
            "agent_name": "pathfinder",
            "cumulative_cost": 0.0,
        }
        mocks[
            "session_manager"
        ].get_latest_turn.return_value = (
            ".teddy/sessions/20250101_120000-test-session/01"
        )
        mocks[
            "session_manager"
        ].resolve_session_from_path.return_value = "20250101_120000-test-session"

        from teddy_executor.adapters.inbound import session_cli_handlers as handlers

        original_loop = handlers._orchestrate_session_loop
        handlers._orchestrate_session_loop = MagicMock()

        try:
            handle_resume_session(
                container=container,
                path="test-session",
                require_approval=False,
                no_copy=True,
                model="new-model",
            )
        finally:
            handlers._orchestrate_session_loop = original_loop

        err = capsys.readouterr().err
        model_line = next(
            (ln for ln in err.splitlines() if ln.startswith("Model:")), ""
        )
        assert model_line == "Model: new-model", (
            f"An explicit --model flag must win in the banner, got: {model_line!r}"
        )

    def test_resume_banner_falls_back_to_the_configured_model_without_override(
        self, capsys
    ):
        """Without a persisted override the banner shows the configured model.

        The stamped per-turn ``model`` is not the resolution input, so it must
        never leak into the banner.
        """
        from teddy_executor.adapters.inbound.session_cli_handlers import (
            handle_resume_session,
        )

        container = self._create_mock_container()
        mocks = container._mocks
        repo: MagicMock = mocks["repo"]
        mocks["config"].get_setting.side_effect = lambda key, default=None: {
            "llm.model": "gpt-4o",
            "agents": {},
            "llm.api_key": "sk-test",  # pragma: allowlist secret
        }.get(key, default)
        repo.load_meta.return_value = {
            "model": "persona/model",
            "agent_name": "developer",
            "cumulative_cost": 0.0,
        }
        mocks[
            "session_manager"
        ].get_latest_turn.return_value = (
            ".teddy/sessions/20250101_120000-test-session/01"
        )
        mocks[
            "session_manager"
        ].resolve_session_from_path.return_value = "20250101_120000-test-session"

        from teddy_executor.adapters.inbound import session_cli_handlers as handlers

        original_loop = handlers._orchestrate_session_loop
        handlers._orchestrate_session_loop = MagicMock()

        try:
            handle_resume_session(
                container=container,
                path="test-session",
                require_approval=False,
                no_copy=True,
                model=None,
            )
        finally:
            handlers._orchestrate_session_loop = original_loop

        err = capsys.readouterr().err
        model_line = next(
            (ln for ln in err.splitlines() if ln.startswith("Model:")), ""
        )
        assert model_line == "Model: gpt-4o", (
            "Without a persisted override the banner must resolve the "
            f"configured model, got: {model_line!r}"
        )
