from __future__ import annotations
import punq


def register_reviewer(container: punq.Container) -> None:
    """Registers the Textual TUI reviewer unconditionally.

    Console mode has been deprecated, so the Textual TUI is the sole plan
    reviewer. No configuration key can select an alternative reviewer.
    """
    from teddy_executor.core.ports.inbound.plan_reviewer import IPlanReviewer
    from teddy_executor.core.ports.outbound import (
        IAgentCatalog,
        IConfigService,
        IFileSystemManager,
        ISessionManager,
        ISystemEnvironment,
    )
    from teddy_executor.adapters.outbound.console_tooling import (
        ConsoleToolingHelper,
    )
    from teddy_executor.core.services.action_dispatcher import ActionDispatcher

    def tui_factory():
        from teddy_executor.adapters.inbound.textual_plan_reviewer import (
            TextualPlanReviewer,
        )
        from teddy_executor.core.services.web_content_service import WebContentService
        from teddy_executor.core.utils.interrupt_guard import InterruptGuard

        return TextualPlanReviewer(
            system_env=container.resolve(ISystemEnvironment),
            file_system=container.resolve(IFileSystemManager),
            console_tooling=container.resolve(ConsoleToolingHelper),
            action_dispatcher=container.resolve(ActionDispatcher),
            web_content_service=container.resolve(WebContentService),
            config_service=container.resolve(IConfigService),
            agent_catalog=container.resolve(IAgentCatalog),
            session_manager=container.resolve(ISessionManager),
            interrupt_guard=container.resolve(InterruptGuard),
        )

    container.register(IPlanReviewer, factory=tui_factory)
