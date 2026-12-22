from abc import ABC, abstractmethod
from typing import Optional, TYPE_CHECKING
from teddy_executor.core.domain.models import ExecutionReport, Plan

if TYPE_CHECKING:
    from teddy_executor.core.domain.models.project_context import ProjectContext


class IRunPlanUseCase(ABC):
    """
    Defines the contract for running a teddy execution plan.
    """

    @abstractmethod
    def execute(  # noqa: PLR0913
        self,
        plan: Optional[Plan] = None,
        plan_content: Optional[str] = None,
        plan_path: Optional[str] = None,
        require_approval: bool = True,
        message: Optional[str] = None,
        project_context: Optional["ProjectContext"] = None,
        pipeline: bool = False,
        allowed_actions: Optional[frozenset[str]] = None,
    ) -> ExecutionReport:
        """
        Executes a plan and returns a report.

        Args:
            plan: An already parsed Plan object.
            plan_content: Raw Markdown content of a plan.
            plan_path: Path to a plan file on disk.
            require_approval: A flag to enable/disable step-by-step user approval.
            message: Optional user instruction to include in the report.
            project_context: Optional context metadata for display and auto-pruning.
        """
        _ = (
            plan,
            plan_content,
            plan_path,
            require_approval,
            message,
            project_context,
            allowed_actions,
        )
        raise NotImplementedError

    @abstractmethod
    def resume(
        self,
        session_name: str,
        require_approval: bool = True,
        project_context: Optional["ProjectContext"] = None,
    ) -> tuple[str, Optional[ExecutionReport]]:
        """
        Intelligently resumes the session based on its state.

        Returns:
            A tuple (actual_session_name, report). The actual_session_name
            is the name under which the turn was executed, which may differ
            from the input if planning renames the session. A session stays
            in a single folder for its lifetime.

        Args:
            session_name: The name of the session to resume.
            require_approval: Whether each action requires user approval.
            project_context: Optional context for the run.
        """
        _ = (session_name, require_approval, project_context)
        raise NotImplementedError
