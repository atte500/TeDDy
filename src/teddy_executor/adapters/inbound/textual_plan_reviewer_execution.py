from __future__ import annotations

import contextlib
import io
import logging
from typing import TYPE_CHECKING, Any

from teddy_executor.core.domain.models.config_schema import ReadConfig
from teddy_executor.core.utils.terminal import emit_user_message

if TYPE_CHECKING:
    from teddy_executor.adapters.inbound.textual_plan_reviewer_app import ReviewerApp
    from teddy_executor.core.domain.models.plan import ActionData
    from teddy_executor.core.domain.models.execution_report import ActionLog


def harvest_action_content(action: Any, instruction_marker: str) -> None:
    """Harvest modified content from a pending temporary file back to the action."""
    import os

    is_valid_path = isinstance(action.pending_temp_file, (str, os.PathLike))
    if not (
        action.pending_temp_file
        and is_valid_path
        and os.path.exists(action.pending_temp_file)
    ):
        return
    try:
        with open(action.pending_temp_file, "r", encoding="utf-8") as f:
            new_content = f.read()
        mapping = {"CREATE": "content", "EXECUTE": "command", "RESEARCH": "queries"}
        if action.type in mapping:
            action.params[mapping[action.type]] = new_content
        os.remove(action.pending_temp_file)
        action.pending_temp_file = None
    except Exception as e:
        import logging

        logging.getLogger(__name__).debug(
            "Failed to harvest action content from %s: %s", action.pending_temp_file, e
        )


def format_action_log(
    log: ActionLog, read_max_lines: int = ReadConfig.max_lines
) -> str:
    """
    Formats an ActionLog entry using the global MarkdownReportFormatter to ensure
    exact formatting consistency with the final execution report.
    """
    from datetime import datetime, timezone

    from teddy_executor.core.domain.models.execution_report import (
        ExecutionReport,
        RunStatus,
        RunSummary,
    )
    from teddy_executor.core.services.markdown_report_formatter import (
        MarkdownReportFormatter,
    )

    now = datetime.now(timezone.utc)
    # Map the action status to a run status for the synthetic report summary
    run_status = RunStatus.SUCCESS
    if log.status.value in ["FAILURE", "SKIPPED"]:
        # Fallback mapping if ActionStatus enum string matches RunStatus
        run_status = getattr(RunStatus, log.status.value, RunStatus.FAILURE)

    synthetic_report = ExecutionReport(
        plan_title=f"{log.action_type} Details",
        run_summary=RunSummary(
            status=run_status,
            start_time=now,
            end_time=now,
        ),
        action_logs=[log],
    )

    formatter = MarkdownReportFormatter(read_max_lines=read_max_lines)
    return formatter.format(synthetic_report)


def resolve_action_parameters(action: ActionData) -> dict[str, Any]:
    """Resolves the full set of parameters for an action, including defaults."""
    from teddy_executor.adapters.inbound.textual_plan_reviewer_helpers import (
        DESCRIPTION_DETAIL_KEY,
    )
    from teddy_executor.core.domain.models.plan import (
        DEFAULT_SIMILARITY_THRESHOLD,
    )

    # Fallbacks keyed by name. A type's own key list below decides which of
    # them it renders, so a destructive verb's flag never reaches another pane.
    defaults: dict[str, Any] = {
        "overwrite": False,
        "match_all": False,
        "allow_failure": False,
        "background": False,
        "recursive": False,
        "timeout": 60.0,
        "similarity_threshold": DEFAULT_SIMILARITY_THRESHOLD,
    }

    # Type-specific relevant parameters
    param_map = {
        "CREATE": ["path", "overwrite", "description"],
        "EDIT": ["path", "match_all", "similarity_threshold", "description"],
        "EXECUTE": [
            "command",
            "allow_failure",
            "background",
            "timeout",
            "tail",
            "description",
        ],
        "READ": ["resource", "lines", "description"],
        "RESEARCH": ["queries", "description"],
        "MOVE": ["source", "destination", "description"],
        "DELETE": ["path", "recursive", "description"],
    }

    keys = param_map.get(action.type, [])
    # Hide description from the detail view to reduce clutter
    keys = [k for k in keys if k != "description"]
    resolved: dict[str, Any] = {}
    for key in keys:
        # Use provided value if exists, else fallback to default (if one exists for that key)
        val = action.params.get(key)
        if val is None and key in defaults:
            val = defaults[key]

        # Format lists as comma-separated strings for clean UI display
        if isinstance(val, list):
            val = ", ".join(map(str, val))

        resolved[key] = val

    # After execution, some parameters are hidden from the preview to reduce clutter
    if action.executed:
        # Hide large content/queries/commands once executed; view via 'd'
        for hidden_key in ["content", "queries", "command", "edits"]:
            resolved.pop(hidden_key, None)

        log = action.action_log
        if log:
            resolved["status"] = log.status.value
            if log.failed_command:
                resolved["failed_command"] = log.failed_command
            # Details are intentionally omitted here; they are viewed via 'd' binding

    # Appended after the executed-state rows above, so the description is the
    # pane's last row in both states: an action's identity is not clutter, and
    # the text a truncated tree row loses stays readable and correctable here.
    if action.description:
        resolved[DESCRIPTION_DETAIL_KEY] = action.description

    return resolved


async def orchestrate_execution(app: ReviewerApp, node: Any, update_fn: Any) -> None:
    """Orchestrates the execution of a single action node."""
    from teddy_executor.core.domain.models.plan import (
        ActionData,
        ExecutionStatus,
        Plan,
    )

    action: Any = node.data
    if (
        not isinstance(action, ActionData)
        or action.executed
        or action.state == ExecutionStatus.RUNNING
    ):
        return

    # Recorded at resolution, so a hand-executed action carries the number of
    # the moment it ran rather than the position it holds in the plan.
    plan = getattr(app, "plan", None)
    if isinstance(plan, Plan) and action.execution_sequence is None:
        action.execution_sequence = plan.next_execution_sequence()

    action.state = ExecutionStatus.RUNNING
    app._refresh_node(node)

    # Harvest modified content from pending_temp_file before execution
    harvest_action_content(action, app.INSTRUCTION_MARKER)

    try:
        import anyio

        from teddy_executor.core.domain.models.execution_report import ActionStatus

        # A hand-executed action runs on a worker thread while SIGINT is
        # delivered to the main thread, so the guard must already be in its
        # EXECUTING phase when the worker starts polling: a press then drains
        # (the shell adapter kills the child and reports interrupted) instead of
        # raising out of the dispatch. A caller that injects no guard keeps the
        # previous behaviour unchanged.
        interrupt_guard = getattr(app, "_interrupt_guard", None)
        bracket = (
            interrupt_guard.enter_executing()
            if interrupt_guard is not None
            else contextlib.nullcontext()
        )
        with bracket:
            log = await anyio.to_thread.run_sync(
                _execute_silently, app._action_dispatcher, action
            )

        action.executed, action.action_log = True, log
        action.state = (
            ExecutionStatus.SUCCESS
            if log.status == ActionStatus.SUCCESS
            else ExecutionStatus.FAILURE
        )

        # For MESSAGE actions, print the user's typed reply to the console
        # since the TUI execution path bypasses SessionOrchestrator.execute()
        # where _print_user_message is called.
        if (
            log.status == ActionStatus.SUCCESS
            and action.type.upper() == "MESSAGE"
            and log.details
            and isinstance(log.details, str)
            and log.details.strip()
        ):
            emit_user_message(log.details)
    except Exception as e:
        logging.getLogger(__name__).debug("Background execution failed: %s", e)
        action.executed, action.state = True, ExecutionStatus.FAILURE
    finally:
        app._refresh_node(node)
        update_fn(app, action)
        app.refresh_bindings()


def _execute_silently(dispatcher: Any, act: Any) -> Any:
    """Helper to run dispatcher silently."""

    logger = logging.getLogger("teddy_executor.core.services.action_dispatcher")
    old_level = logger.level
    logger.setLevel(logging.WARNING)
    f = io.StringIO()
    try:
        with contextlib.redirect_stdout(f), contextlib.redirect_stderr(f):
            return dispatcher.dispatch_and_execute(act)
    finally:
        logger.setLevel(old_level)


async def execute_step_logic(app: ReviewerApp, node: Any, update_fn: Any) -> None:
    """Executes the action with real-time state transitions and feedback."""
    await orchestrate_execution(app, node, update_fn)
