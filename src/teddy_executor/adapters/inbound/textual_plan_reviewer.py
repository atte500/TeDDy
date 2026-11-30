from __future__ import annotations

import os
from typing import TYPE_CHECKING, Optional

from teddy_executor.adapters.inbound.textual_plan_reviewer_app import ReviewerApp
from teddy_executor.core.ports.inbound.plan_reviewer import IPlanReviewer
from teddy_executor.core.utils.stdin_ownership import stdin_owned

if TYPE_CHECKING:
    from teddy_executor.adapters.outbound.console_tooling import ConsoleToolingHelper
    from teddy_executor.core.domain.models.plan import ActionData, Plan
    from teddy_executor.core.domain.models.project_context import ProjectContext
    from teddy_executor.core.ports.outbound.agent_catalog import IAgentCatalog
    from teddy_executor.core.ports.outbound.config_service import IConfigService
    from teddy_executor.core.ports.outbound.file_system_manager import (
        IFileSystemManager,
    )
    from teddy_executor.core.ports.outbound.session_manager import ISessionManager
    from teddy_executor.core.ports.outbound.system_environment import ISystemEnvironment
    from teddy_executor.core.services.action_dispatcher import ActionDispatcher
    from teddy_executor.core.services.web_content_service import WebContentService
    from teddy_executor.core.utils.interrupt_guard import InterruptGuard


class TextualPlanReviewer(IPlanReviewer):
    """
    Implements IPlanReviewer using the Textual TUI framework.
    """

    def __init__(  # noqa: PLR0913 - injects the port set plus optional handles
        self,
        system_env: ISystemEnvironment,
        file_system: IFileSystemManager,
        console_tooling: ConsoleToolingHelper,
        action_dispatcher: ActionDispatcher,
        web_content_service: Optional[WebContentService] = None,
        config_service: Optional[IConfigService] = None,
        agent_catalog: Optional[IAgentCatalog] = None,
        session_manager: Optional[ISessionManager] = None,
        interrupt_guard: Optional[InterruptGuard] = None,
    ):
        self._system_env = system_env
        self._file_system = file_system
        self._console_tooling = console_tooling
        self._action_dispatcher = action_dispatcher
        self._web_content_service = web_content_service
        self._config_service = config_service
        self._agent_catalog = agent_catalog
        self._session_manager = session_manager
        self._interrupt_guard = interrupt_guard

    def review(
        self, plan: Plan, project_context: Optional[ProjectContext] = None
    ) -> Optional[Plan]:
        """
        Initiates the interactive review process using the Textual TUI.
        """
        return self._run_app(plan, project_context=project_context)

    def review_action(
        self,
        action: "ActionData",
        _total_actions: int,
        agent_name: Optional[str] = None,
    ) -> tuple[bool, str]:
        """
        For the TUI, per-action review is handled in bulk by review_plan.
        This method always returns True to allow the loop to proceed with selections.
        """
        _ = agent_name  # Mark as used for vulture
        return True, ""

    def _run_app(
        self, plan: Plan, project_context: Optional[ProjectContext] = None
    ) -> Optional[Plan]:
        """
        Internal helper to launch the Textual app.
        Separated to allow for easier testing and mocking.
        """
        app = ReviewerApp(
            plan=plan,
            system_env=self._system_env,
            console_tooling=self._console_tooling,
            action_dispatcher=self._action_dispatcher,
            file_system=self._file_system,
            project_context=project_context,
            web_content_service=self._web_content_service,
            config_service=self._config_service,
            agent_catalog=self._agent_catalog,
            session_manager=self._session_manager,
            interrupt_guard=self._interrupt_guard,
        )
        # The session-level quit-key reader polls stdin for the whole turn
        # loop; Textual owns the keyboard for the app's lifetime, so claim
        # stdin ownership here (the reader backs off), keeping the TUI's own
        # `q`-to-cancel binding working while the persistent reader is live.
        with stdin_owned():
            result = app.run()
        if os.getenv("TEDDY_DEBUG") and result:
            print(
                f"\n[DEBUG] ReviewerApp.run() returned plan with {len(result.actions)} actions."
            )
        return result
