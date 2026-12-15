import os
import shutil
import tempfile
from pathlib import Path
from typing import Any, Optional, TypeVar, cast
from unittest.mock import Mock
import teddy_executor.__main__
from teddy_executor.container import create_container
from tests.harness.setup.real_adapter_mixin import RealAdapterMixin
from tests.harness.setup.mocking import (
    POSIXPathMock,
    apply_tree_generator_defaults,
    register_mock,
)

T = TypeVar("T")


class TestEnvironment(RealAdapterMixin):
    """
    Setup component in the Test Harness Triad.
    Manages the lifecycle of the DI container and workspace isolation.
    """

    __test__ = False

    def __init__(self, monkeypatch, workspace: Optional[Path] = None):
        self._monkeypatch = monkeypatch
        self.workspace = workspace
        self._is_managed_workspace = workspace is None
        self.container: Optional[teddy_executor.container.punq.Container] = None

    @property
    def _container(self) -> teddy_executor.container.punq.Container:
        """Type-safe internal access to the container."""
        if self.container is None:
            raise RuntimeError(
                "TestEnvironment.setup() must be called before accessing the container."
            )
        return self.container

    # Real adapter registration methods moved to RealAdapterMixin

    def setup(self) -> "TestEnvironment":
        """Initializes a fresh container and patches the global CLI container."""
        if self._is_managed_workspace:
            # Use system temp directory (e.g., /tmp/) to avoid spaces in the project path
            tmp_dir = tempfile.mkdtemp(prefix="teddy_test_")
            self.workspace = Path(tmp_dir)

        if self.container is None:
            self.container = create_container()
        self._register_default_mocks()

        self._deep_swap_container()

        # Legacy Compatibility: If a workspace was EXPLICITLY provided, anchor real adapters.
        # For managed workspaces (automated), we stay with mocks by default.
        if not self._is_managed_workspace and self.workspace:
            self._anchor_workspace()

        return self

    def _deep_swap_container(self) -> None:
        """
        Forcefully replaces the global container singleton.
        This bypasses punq's internal shadowing (where an 'instance' registration
        prevents subsequent re-registration of the same key).
        """
        import teddy_executor.container

        # 1. Update the local container reference
        # 2. Monkeypatch the global container used by the CLI
        self._monkeypatch.setattr(
            teddy_executor.container, "_container", self.container
        )

        # 3. Ensure the getter returns the correctly patched container
        # Note: This is redundant but ensures maximum visibility
        self._monkeypatch.setattr(
            teddy_executor.container, "get_container", lambda: self.container
        )

        # 4. Ensure the CLI entry point uses the test container during acceptance tests
        self._monkeypatch.setattr(
            teddy_executor.__main__, "get_container", lambda: self.container
        )

    def _register_default_mocks(self) -> None:
        """Registers mocks for side-effect-prone outbound ports (PLR0915)."""
        self._register_system_mocks()
        self._register_ui_mocks()
        self._register_ai_mocks()
        self._register_io_mocks()

    def _register_system_mocks(self) -> None:
        from teddy_executor.core.domain.models.drift_report import DriftReport
        from teddy_executor.core.ports.inbound.init import IInitUseCase
        from teddy_executor.core.ports.outbound import (
            IShellExecutor,
            ISystemEnvironment,
            ISessionLoopGuard,
        )

        init_mock = self.mock_port(IInitUseCase)
        # Contract-faithful default: IInitUseCase.check_drift() must return a
        # real DriftReport (never a bare Mock), so session-driving tests that
        # reach the drift-advice path observe "no drift" instead of crashing on
        # a dynamic double's missing __len__.
        init_mock.check_drift.return_value = DriftReport()
        self.mock_port(ISystemEnvironment)
        self.mock_port(IShellExecutor)
        self.mock_port(ISessionLoopGuard)

    def _register_ui_mocks(self) -> None:
        import typer
        from teddy_executor.core.ports.inbound.plan_reviewer import IPlanReviewer
        from teddy_executor.core.ports.outbound import IUserInteractor

        mock_interactor = self.mock_port(IUserInteractor)
        # Ensure messages are visible in CLI output for assertions
        mock_interactor.display_message.side_effect = lambda m: typer.echo(m)
        self.mock_port(IPlanReviewer)

    def _register_ai_mocks(self) -> None:
        from teddy_executor.core.ports.outbound import (
            ILlmClient,
            IWebScraper,
            IWebSearcher,
        )

        mock_llm = self.mock_port(ILlmClient)
        mock_response = POSIXPathMock()
        mock_response.choices = [POSIXPathMock()]
        mock_response.choices[
            0
        ].message.content = "# Plan\n## Action Plan\n### EXECUTE\necho 1"
        mock_response.model = "test-model"
        mock_llm.get_completion.return_value = mock_response

        self.mock_port(IWebScraper)
        self.mock_port(IWebSearcher)

    def _register_io_mocks(self) -> None:
        from teddy_executor.core.ports.outbound import (
            IConfigService,
            IEnvironmentInspector,
            IFileSystemManager,
            IRepoTreeGenerator,
        )

        self.mock_port(IFileSystemManager)
        self.mock_port(IConfigService)

        mock_tree = self.mock_port(IRepoTreeGenerator)
        apply_tree_generator_defaults(mock_tree)

        mock_inspector = self.mock_port(IEnvironmentInspector)
        mock_inspector.get_git_status.return_value = None

    # with_real_filesystem and with_real_init_service moved to RealAdapterMixin

    def _anchor_workspace(self) -> None:
        """Deprecated: Use with_real_filesystem() and with_real_init_service() instead."""
        self.with_real_filesystem()
        self.with_real_init_service()

    def mock_port(self, port_type: Any) -> Any:
        """
        Creates, registers, and returns a POSIXPathMock for a specific port.
        This is the preferred way to mock dependencies in tests.
        """
        mock = register_mock(self._container, port_type)
        self._apply_mock_defaults(port_type, mock)
        return mock

    def with_agent_catalog(self, catalog: Optional[Any] = None) -> "TestEnvironment":
        """
        Binds an in-memory agent roster under ``IAgentCatalog``.

        Reviewer tests drive the populated, empty, and failing rosters through
        this double instead of reading ``.teddy/prompts/``, which the
        composition root does not register at all yet. Omitting ``catalog``
        binds a fresh double holding the bundled persona roster.
        """
        from teddy_executor.core.ports.outbound import IAgentCatalog
        from tests.harness.setup.fake_agent_catalog import FakeAgentCatalog

        roster = catalog if catalog is not None else FakeAgentCatalog()
        self._container.register(IAgentCatalog, instance=roster)
        return self

    def _apply_mock_defaults(self, port_type: Any, mock: Any) -> None:
        """Applies happy-path defaults to specific port types."""
        from teddy_executor.core.ports.inbound.plan_reviewer import IPlanReviewer
        from teddy_executor.core.ports.outbound import (
            IConfigService,
            IFileSystemManager,
            ILlmClient,
            ISessionLoopGuard,
            IShellExecutor,
            ISystemEnvironment,
            IUserInteractor,
        )

        handlers = {
            IFileSystemManager: self._apply_fs_defaults,
            IPlanReviewer: self._apply_reviewer_defaults,
            ILlmClient: self._apply_llm_defaults,
            IConfigService: self._apply_config_defaults,
            IShellExecutor: self._apply_shell_defaults,
            ISystemEnvironment: self._apply_env_defaults,
            IUserInteractor: self._apply_interactor_defaults,
            ISessionLoopGuard: self._apply_loop_guard_defaults,
        }

        if handler := handlers.get(port_type):
            handler(mock)

    def _apply_fs_defaults(self, mock: Any) -> None:
        mock.path_exists.return_value = False
        mock.get_context_paths.return_value = {}
        mock.read_files_in_vault.return_value = {}
        mock.read_file.return_value = ""
        # Happy-path default: exclusive creation succeeds (claim won).
        # Collision tests override this explicitly via side_effect.
        mock.create_directory_exclusive.return_value = True

    def _apply_reviewer_defaults(self, mock: Any) -> None:
        mock.review.side_effect = lambda p, **kwargs: p
        mock.review_action.return_value = (True, "")

    def _apply_llm_defaults(self, mock: Any) -> None:
        from teddy_executor.core.domain.models.token_usage import TokenUsage

        mock.validate_config.return_value = []
        mock.get_completion_cost.return_value = 0.0
        mock.get_token_count.return_value = 0
        mock.get_text_token_count.return_value = 0
        mock.get_context_window.return_value = 128000
        mock.get_token_usage.return_value = TokenUsage()

    def _apply_config_defaults(self, mock: Any) -> None:
        from teddy_executor.core.domain.models.config_schema import DEFAULT_APP_CONFIG

        mock.get_config_path.return_value = ".teddy/config.yaml"

        # The harness mock pins `editor` to the "disabled" sentinel so that
        # preflight editor validation is inert for CLI-driving tests (it never
        # prompts). `plan.max_retries` answers the schema default so a planning
        # turn never reads None for the declared retry bound. Every other key
        # mirrors IConfigService.get_setting by returning the caller-supplied
        # default. Tests that exercise editor behaviour override this
        # explicitly (e.g. the `_configure_editor` get_setting.side_effect
        # helper).
        def _get_setting(key: str, default: Any = None) -> Any:
            if key == "editor":
                return "disabled"
            if key == "llm.api_key":
                # A configured key keeps the required-key preflight inert once a
                # test opts into a TTY via with_tty(True); otherwise the
                # interactive key prompt would consume the test's piped input.
                return "sk-test-key"  # pragma: allowlist secret
            if key == "plan.max_retries":
                return DEFAULT_APP_CONFIG.plan.max_retries
            return default

        mock.get_setting.side_effect = _get_setting

    def _apply_shell_defaults(self, mock: Any) -> None:
        mock.execute.return_value = {"stdout": "", "stderr": "", "return_code": 0}

    def _apply_env_defaults(self, mock: Any) -> None:
        mock.get_env.return_value = None
        mock.which.return_value = None
        # Deterministic TTY signal for the editor-setup gate (Slice 00-26): an
        # unconfigured auto-specced isatty() returns a truthy MagicMock, which
        # would make every CLI-driving test look as though it runs on a TTY.
        # Pin it False by default; with_tty() opts a test into TTY-on/off.
        mock.isatty.return_value = False

    def _apply_interactor_defaults(self, mock: Any) -> None:
        mock.confirm_action.return_value = (True, "")
        mock.confirm_manual_handoff.return_value = (True, "")
        mock.ask_question.return_value = ""
        # The waiting operations are display-only no-ops whose contract is
        # "returns None". An unregistered auto-specced call would answer with a
        # truthy child mock instead, so the answers are registered explicitly
        # while the calls stay recorded for bracketing-order assertions.
        mock.begin_waiting.return_value = None
        mock.end_waiting.return_value = None

    def _apply_loop_guard_defaults(self, mock: Any) -> None:
        import os

        max_turns = int(os.getenv("TEDDY_MAX_TURNS", "1"))

        def _side_effect(turn_count, cost, require_approval):
            if turn_count < max_turns:
                return True, None
            return False, "Test guardrail limit reached."

        mock.should_continue.side_effect = _side_effect

    def get_service(self, service_type: Any) -> Any:
        """Resolves a service from the test-configured container."""
        if not self.container:
            raise RuntimeError(
                "TestEnvironment.setup() must be called before get_service()"
            )
        return self.container.resolve(service_type)

    def with_tty(self, value: bool = True) -> "TestEnvironment":
        """Forces the mocked ``ISystemEnvironment`` double to report a TTY.

        Mock-only toggle (Slice 00-26): sets the auto-specced
        ``ISystemEnvironment`` double's ``isatty()`` return value so behavioural
        tests can deterministically opt into TTY-on / TTY-off. Returns ``self``
        for chaining, mirroring the ``with_real_*`` mixin helpers.
        """
        from teddy_executor.core.ports.outbound import ISystemEnvironment

        self.get_service(ISystemEnvironment).isatty.return_value = value
        return self

    def get_mock_filesystem(self) -> Mock:
        from teddy_executor.core.ports.outbound import IFileSystemManager

        return cast(Mock, self.get_service(IFileSystemManager))

    def get_mock_shell(self) -> Mock:
        from teddy_executor.core.ports.outbound import IShellExecutor

        return self.get_service(IShellExecutor)  # type: ignore

    def get_mock_user_interactor(self) -> Mock:
        from teddy_executor.core.ports.outbound import IUserInteractor

        return self.get_service(IUserInteractor)  # type: ignore

    def create_batch_files(
        self, base_path: Path, count: int, prefix: str = "file"
    ) -> None:
        """
        High-speed batch file creation for performance testing.
        Uses lower-level OS calls to minimize overhead.
        """
        base_path.mkdir(parents=True, exist_ok=True)
        # Using string paths and os.open is significantly faster for large batches
        str_base = str(base_path)
        for i in range(count):
            full_path = os.path.join(str_base, f"{prefix}_{i}.py")
            os.close(os.open(full_path, os.O_CREAT | os.O_WRONLY))

    def without_reviewer(self):
        """Explicitly disables the plan reviewer for the current test."""
        from teddy_executor.core.ports.inbound.plan_reviewer import IPlanReviewer
        from teddy_executor.core.ports.inbound.run_plan_use_case import IRunPlanUseCase
        from teddy_executor.core.services.execution_orchestrator import (
            ExecutionOrchestrator,
        )

        # 1. Clear any existing reviewer registration
        self._container.register(IPlanReviewer, instance=None)

        # 2. Re-register the orchestrator to ensure it's instantiated with plan_reviewer=None
        from teddy_executor.core.ports.inbound.plan_parser import IPlanParser
        from teddy_executor.core.ports.inbound.plan_validator import IPlanValidator
        from teddy_executor.core.ports.outbound import (
            IFileSystemManager,
            IUserInteractor,
        )
        from teddy_executor.core.ports.outbound.execution_report_assembler import (
            IExecutionReportAssembler,
        )
        from teddy_executor.core.services.action_executor import ActionExecutor

        from teddy_executor.core.domain.models.orchestrator_ports import (
            OrchestratorPorts,
        )
        from teddy_executor.core.utils.interrupt_guard import InterruptGuard

        self._container.register(
            IRunPlanUseCase,
            factory=lambda: ExecutionOrchestrator(
                ports=OrchestratorPorts(
                    plan_parser=self._container.resolve(IPlanParser),
                    plan_validator=self._container.resolve(IPlanValidator),
                    action_executor=self._container.resolve(ActionExecutor),
                    file_system_manager=self._container.resolve(IFileSystemManager),
                    report_assembler=self._container.resolve(IExecutionReportAssembler),
                    user_interactor=self._container.resolve(IUserInteractor),
                    plan_reviewer=None,
                    interrupt_guard=self._container.resolve(InterruptGuard),
                )
            ),
        )
        return self

    def teardown(self):
        """Cleans up monkeypatches and resets state."""
        # Monkeypatching is automatically handled by the pytest fixture
        if self._is_managed_workspace and self.workspace and self.workspace.exists():
            shutil.rmtree(self.workspace, ignore_errors=True)
