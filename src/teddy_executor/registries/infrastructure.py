from __future__ import annotations

import time

import punq

from teddy_executor.core.domain.models.config_schema import DEFAULT_APP_CONFIG


def register_infrastructure(container: punq.Container) -> None:
    """Registers core OS and infrastructure adapters."""
    from rich.console import Console

    from teddy_executor.core.ports.outbound import (
        IConfigService,
        IEnvironmentInspector,
        IFileSystemManager,
        ILlmClient,
        IPdfExtractor,
        IRepoTreeGenerator,
        IShellExecutor,
        ISystemEnvironment,
        ITimeService,
        IUserInteractor,
        IWebContentCache,
        IWebScraper,
        IWebSearcher,
    )
    from teddy_executor.adapters.outbound.console_interactor import (
        ConsoleInteractorAdapter,
    )
    from teddy_executor.adapters.outbound.console_waiting_indicator import (
        IWaitingIndicator,
        create_indicator,
    )
    from teddy_executor.core.utils.message_renderer import inline_code_theme
    from teddy_executor.adapters.outbound.litellm_adapter import (
        LiteLLMAdapter,
        IOpenRouterHydrator,
    )
    from teddy_executor.adapters.outbound.openrouter_hydrator import (
        OpenRouterMetadataHydrator,
    )
    from teddy_executor.adapters.outbound.local_file_system_adapter import (
        LocalFileSystemAdapter,
    )
    from teddy_executor.adapters.outbound.local_repo_tree_generator import (
        LocalRepoTreeGenerator,
    )
    from teddy_executor.adapters.outbound.console_tooling import ConsoleToolingHelper
    from teddy_executor.adapters.outbound.shell_adapter import ShellAdapter
    from teddy_executor.adapters.outbound.shell_command_builder import (
        ShellCommandBuilder,
    )
    from teddy_executor.core.utils.interrupt_guard import InterruptGuard
    from teddy_executor.adapters.outbound.system_environment_adapter import (
        SystemEnvironmentAdapter,
    )
    from teddy_executor.adapters.outbound.system_environment_inspector import (
        SystemEnvironmentInspector,
    )
    from teddy_executor.adapters.outbound.system_time_adapter import SystemTimeAdapter
    from teddy_executor.adapters.outbound.pypdf_extractor import PypdfExtractor
    from teddy_executor.adapters.outbound.web_content_cache_adapter import (
        WebContentCacheAdapter,
    )
    from teddy_executor.adapters.outbound.web_scraper_adapter import WebScraperAdapter
    from teddy_executor.adapters.outbound.web_searcher_adapter import WebSearcherAdapter
    from teddy_executor.adapters.outbound.yaml_config_adapter import YamlConfigAdapter

    container.register(
        ISystemEnvironment,
        factory=lambda: SystemEnvironmentAdapter(),
        scope=punq.Scope.transient,
    )
    container.register(
        IEnvironmentInspector,
        factory=lambda: SystemEnvironmentInspector(),
        scope=punq.Scope.transient,
    )
    container.register(
        ITimeService,
        factory=lambda: SystemTimeAdapter(),
        scope=punq.Scope.transient,
    )
    container.register(
        ShellCommandBuilder,
        factory=lambda: ShellCommandBuilder(),
        scope=punq.Scope.transient,
    )

    container.register(
        IShellExecutor,
        factory=lambda: ShellAdapter(
            command_builder=container.resolve(ShellCommandBuilder),
            max_execute_lines=container.resolve(IConfigService).get_setting(
                "execute.max_output_lines", 100
            ),
            # Shared process-global guard: the SAME instance the session-loop
            # boundary installs and the orchestrator drains, so an in-flight
            # command observes the user's interrupt and is terminated.
            interrupt_guard=container.resolve(InterruptGuard),
        ),
        scope=punq.Scope.transient,
    )

    from teddy_executor.core.ports.inbound.edit_simulator import IEditSimulator

    container.register(
        IFileSystemManager,
        factory=lambda: LocalFileSystemAdapter(
            edit_simulator=container.resolve(IEditSimulator),
            max_read_lines=container.resolve(IConfigService).get_setting(
                "read.max_lines"
            ),
        ),
        scope=punq.Scope.transient,
    )

    container.register(IPdfExtractor, PypdfExtractor, scope=punq.Scope.transient)

    container.register(
        IWebContentCache,
        WebContentCacheAdapter,
        scope=punq.Scope.transient,
    )
    container.register(
        IWebScraper,
        factory=lambda: WebScraperAdapter(
            config_service=container.resolve(IConfigService),
            pdf_extractor=container.resolve(IPdfExtractor),
        ),
        scope=punq.Scope.transient,
    )

    # Documented exception to the transient convention: one process owns one
    # terminal, so the SAME WaitingIndicator must serve the whole session
    # funnel. The planner opens the transient wait while the session
    # orchestrator and lifecycle funnel erase it after the plan header prints;
    # the erase must reach the same indicator or it lands on a closed region and
    # the held wait leaks under the printed header in production. The interactor
    # itself stays transient so each resolve snapshots the persisted config
    # (the one-time editor gate writes the choice mid-session). Mirrors the
    # InterruptGuard / IQuitKeyListener process-global singleton precedent.
    container.register(
        IWaitingIndicator,
        factory=lambda: create_indicator(
            Console(theme=inline_code_theme(), stderr=True)
        ),
        scope=punq.Scope.singleton,
    )
    container.register(
        IUserInteractor,
        factory=lambda: ConsoleInteractorAdapter(
            system_env=container.resolve(ISystemEnvironment),
            config_service=container.resolve(IConfigService),
            waiting_indicator=container.resolve(IWaitingIndicator),
        ),
        scope=punq.Scope.transient,
    )

    container.register(
        IWebSearcher,
        factory=lambda: WebSearcherAdapter(
            config_service=container.resolve(IConfigService),
        ),
        scope=punq.Scope.transient,
    )
    container.register(
        IConfigService, factory=lambda: YamlConfigAdapter(), scope=punq.Scope.transient
    )
    container.register(
        IOpenRouterHydrator,
        factory=lambda: OpenRouterMetadataHydrator(
            cache_path=OpenRouterMetadataHydrator.CACHE_PATH,
            config_service=container.resolve(IConfigService),
        ),
        scope=punq.Scope.singleton,
    )
    container.register(
        ILlmClient,
        factory=lambda: LiteLLMAdapter(
            config_service=container.resolve(IConfigService),
            hydrator=container.resolve(IOpenRouterHydrator),
            time_service=container.resolve(ITimeService),
            # The retry budget measures a window of elapsed monotonic time, so
            # the composition root states the production clock explicitly
            # instead of leaving the adapter to fall back to one.
            monotonic=time.monotonic,
        ),
        scope=punq.Scope.transient,
    )
    container.register(
        IRepoTreeGenerator,
        factory=lambda: LocalRepoTreeGenerator(
            max_depth=container.resolve(IConfigService).get_setting(
                "context.max_depth", DEFAULT_APP_CONFIG.context.max_depth
            ),
            max_children=container.resolve(IConfigService).get_setting(
                "context.max_children",
                DEFAULT_APP_CONFIG.context.max_children,
            ),
        ),
        scope=punq.Scope.transient,
    )
    container.register(
        ConsoleToolingHelper,
        factory=lambda: ConsoleToolingHelper(
            system_env=container.resolve(ISystemEnvironment),
            config_service=container.resolve(IConfigService),
        ),
        scope=punq.Scope.transient,
    )
