from abc import ABC, abstractmethod
from typing import Dict, Optional, Sequence

from teddy_executor.core.domain.models import ProjectContext


class IPlanningUseCase(ABC):
    """
    Defines the contract for generating an AI plan.
    """

    @abstractmethod
    def generate_plan(
        self,
        user_message: Optional[str],
        turn_dir: str,
        context_files: Optional[Dict[str, Sequence[str]]] = None,
        *,
        hold_wait: bool = False,
    ) -> tuple[str, float, ProjectContext]:
        """
        Generates a new plan.md file based on context and user message.

        Args:
            user_message: The instructions from the user.
            turn_dir: The directory where artifacts for the turn are stored.
            context_files: Optional scoped context files to include. If None,
                implementations should auto-resolve session/turn manifests
                from turn_dir.
            hold_wait: Whether a successful generation leaves the transient wait
                region open for the caller to close once the plan is visible; a
                failure or interrupt still erases it.

        Returns:
            A tuple of (plan_path, turn_cost, project_context).
        """
        pass
