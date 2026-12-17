import logging
from datetime import datetime, timezone
from typing import Any, Sequence

from teddy_executor.core.domain.models.exceptions import EmptyModelResponseError
from teddy_executor.core.domain.models.execution_report import (
    ExecutionReport,
    RunStatus,
    RunSummary,
)

logger = logging.getLogger(__name__)


class SessionReplanner:
    """
    Orchestrates the feedback and planning logic for the Automated Re-plan Loop.
    """

    def __init__(self, file_system_manager, planning_service):
        self._file_system_manager = file_system_manager
        self._planning_service = planning_service

    def build_failure_report(  # noqa: PLR0913
        self,
        errors: list[str],
        title: str,
        rationale: str,
        failed_resources: dict[str, str],
        validation_ast: str | None = None,
        original_actions: Sequence[Any] | None = None,
        is_session: bool = False,
    ) -> ExecutionReport:
        """Creates a validation failure report."""
        now = datetime.now(timezone.utc)
        summary = RunSummary(
            status=RunStatus.VALIDATION_FAILED,
            start_time=now,
            end_time=now,
            error="Plan validation failed.",
        )
        return ExecutionReport(
            run_summary=summary,
            plan_title=title,
            rationale=rationale,
            original_actions=original_actions or [],
            action_logs=[],
            validation_result=errors,
            validation_ast=validation_ast,
            failed_resources=failed_resources,
            is_session=is_session,
        )

    def trigger_replan_turn(self, next_turn_dir: str) -> None:
        """Requests a corrected plan in the next turn directory.

        A nested empty completion is tolerated rather than propagated: the next
        turn keeps its empty ``plan.md`` and the CLI turn loop retries planning
        on its next iteration, bounded by ``SessionLoopGuard``.
        """
        try:
            self._planning_service.generate_plan(
                user_message=None, turn_dir=next_turn_dir
            )
        except EmptyModelResponseError as exc:
            # The empty plan stays on disk for the loop to retry; record the
            # tolerated failure instead of crashing the session.
            logger.warning(
                "Replan generation for %s returned an empty response: %s",
                next_turn_dir,
                exc,
            )

    def gather_failed_resources(
        self, errors: list, is_session: bool = False
    ) -> dict[str, str]:
        """Collects the contents of files that caused validation errors.
        If is_session is True, skip I/O since Resource Contents are already in input.md.
        """
        if is_session:
            return {}
        resources = {}
        for error in errors:
            path = getattr(error, "file_path", None)
            if path:
                try:
                    clean_path = path.lstrip("/")
                    if self._file_system_manager.path_exists(clean_path):
                        resources[path] = self._file_system_manager.read_file(
                            clean_path
                        )
                except Exception:  # nosec B112
                    # Best effort resource gathering; skip if file is unreadable
                    continue
        return resources
