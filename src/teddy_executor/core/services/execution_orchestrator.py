import logging
from contextlib import ExitStack
from datetime import datetime
from pathlib import Path

from typing import Any, Optional

from teddy_executor.core.domain.models import (
    ActionData,
    ActionLog,
    ExecutionReport,
    Plan,
    ReportAssemblyData,
    ActionStatus,
)
from teddy_executor.core.ports.inbound.plan_parser import InvalidPlanError
from teddy_executor.core.ports.inbound.run_plan_use_case import IRunPlanUseCase
from teddy_executor.core.ports.outbound.session_manager import EXECUTION_STARTED_MARKER
from teddy_executor.core.domain.models.orchestrator_ports import OrchestratorPorts
from teddy_executor.core.utils.interrupt_guard import INTERRUPT_REASON
from teddy_executor.core.utils.paths import session_root_from_plan_path

logger = logging.getLogger(__name__)


class ExecutionOrchestrator(IRunPlanUseCase):
    def __init__(
        self,
        ports: OrchestratorPorts,
    ):
        self._plan_parser = ports.plan_parser
        self._plan_validator = ports.plan_validator
        self._action_executor = ports.action_executor
        self._file_system_manager = ports.file_system_manager
        self._report_assembler = ports.report_assembler
        self._user_interactor = ports.user_interactor
        self._plan_reviewer = ports.plan_reviewer
        self._interrupt_guard = ports.interrupt_guard

    def _perform_interactive_review(
        self,
        plan: Plan,
        require_approval: bool,
        project_context: Optional[Any] = None,
    ) -> Plan | None:
        """Allows the user to review and modify the plan before execution."""
        # Scenario: Communication Turns (MESSAGE) bypass TUI
        # Single-action communication turns bypass approval for fluid conversation.
        if plan.is_communication_turn():
            return plan

        # We only call the bulk review (TUI) if require_approval is True AND a
        # reviewer is present.
        if require_approval and self._plan_reviewer:
            reviewed_plan = self._plan_reviewer.review(
                plan, project_context=project_context
            )
            # Harden against Mocks in tests: if it's not a Plan or None, use the original plan
            if reviewed_plan is not None and not isinstance(reviewed_plan, Plan):
                return plan
            return reviewed_plan
        return plan

    def _process_plan_actions(
        self, plan: Plan, require_approval: bool, pipeline: bool = False
    ) -> list[ActionLog]:
        """Iterates through actions and dispatches them."""
        # Reset file hashes at the start of each plan execution to prevent
        # stale hashes from previous turns from causing false pre-check failures.
        self._action_executor.reset_file_hashes()

        action_logs: list[tuple[ActionLog, int]] = []
        halt_execution = False
        self._emit_preexecuted_console_prelude(plan)
        with ExitStack() as stack:
            if self._interrupt_guard is not None:
                # EXECUTING phase (two-phase Ctrl+C): a signal during dispatch
                # sets the guard's drain flag instead of raising, letting the
                # in-flight action finish; the session-loop boundary owns the
                # handler lifecycle. Guard-optional: None-guard construction
                # sites keep the exact pre-wiring behavior.
                stack.enter_context(self._interrupt_guard.enter_executing())
            for action in plan.actions:
                guard = self._interrupt_guard
                if guard is not None and guard.interrupted.is_set():
                    # Two-phase Ctrl+C drain: the signal arrived while the
                    # previous action was in flight. Every remaining action
                    # is skipped with the interrupt reason and the loop
                    # exits normally so the report keeps the full audit
                    # trail (finalize_turn still runs at the boundary).
                    action_logs.append(
                        (
                            self._action_executor.handle_skipped_action(
                                action, INTERRUPT_REASON
                            ),
                            self._stamp_action(plan, action),
                        )
                    )
                    continue
                action_log, should_halt = self._handle_action_in_loop(
                    action, plan, require_approval, halt_execution, pipeline
                )
                action_logs.append((action_log, self._stamp_action(plan, action)))
                if should_halt:
                    halt_execution = True
        return self._order_logs_by_sequence(action_logs)

    def _stamp_action(self, plan: Plan, action: ActionData) -> int:
        """Records where the action entered this run's execution order.

        An action that already carries a sequence keeps it: a hand-executed
        action was numbered when the reviewer ran it, so re-stamping would
        collapse the interleaving between it and the batch that followed.
        """
        sequence = action.execution_sequence
        if sequence is None:
            sequence = plan.next_execution_sequence()
            action.execution_sequence = sequence
        return sequence

    def _emit_preexecuted_console_prelude(self, plan: Plan) -> None:
        """Announces reused actions before the batch's lines stream.

        A hand-executed action ran before anything the loop dispatches, so its
        lines belong ahead of the batch's, in the order the stamps record. An
        action carrying no sequence is numbered here first, so its
        announcement and its position in the report cannot disagree.
        """
        reused = [
            action
            for action in plan.actions
            if action.executed and action.action_log is not None
        ]
        for action in reused:
            self._stamp_action(plan, action)
        reused.sort(key=lambda action: action.execution_sequence or 0)
        for action in reused:
            assert action.action_log is not None, "A reused action must carry a log."
            self._emit_preexecuted_console_log(action, action.action_log)

    def _order_logs_by_sequence(
        self, action_logs: list[tuple[ActionLog, int]]
    ) -> list[ActionLog]:
        """Returns the logs in the order their actions actually ran.

        Stamping happens at the single append site, so every entry carries a
        sequence; a stable sort leaves equally numbered entries in the order
        they were appended.
        """
        return [log for log, _sequence in sorted(action_logs, key=lambda e: e[1])]

    def _emit_preexecuted_console_log(
        self, action: ActionData, action_log: ActionLog
    ) -> None:
        """Emit the console lines a freshly dispatched action would log.

        Actions executed manually in the TUI run silently, so on plan
        submission the orchestrator re-emits the same progress lines
        ``ActionDispatcher`` logs for freshly dispatched actions
        (``{ACTION} - {description}`` then the uppercase status). MESSAGE
        actions stay silent, matching the dispatcher.
        """
        action_name = action.type.upper()
        if action_name == "MESSAGE":
            return
        log_desc = f" - {action.description}" if action.description else ""
        logger.info(f"{action_name}{log_desc}")
        logger.info(action_log.status.value.upper())

    def _handle_action_in_loop(
        self,
        action: ActionData,
        plan: Plan,
        require_approval: bool,
        halt_execution: bool,
        pipeline: bool = False,
    ) -> tuple[ActionLog, bool]:
        """Logic for processing a single action within the execution loop."""
        if halt_execution:
            return (
                self._action_executor.handle_skipped_action(
                    action,
                    "Skipped because a previous action failed. (Hint: use 'Allow Failure: true' in EXECUTE, READ, MOVE, or DELETE actions to continue.)",
                ),
                True,
            )

        if action.executed and action.action_log:
            should_halt = (
                action.action_log.status == ActionStatus.FAILURE
                and not action.params.get("allow_failure")
            )
            return action.action_log, should_halt

        if not action.selected:
            reason = "User deselected this action in the plan reviewer."
            return (
                self._action_executor.handle_skipped_action(action, reason),
                False,
            )

        try:
            action_log, captured_message = self._dispatch_single_action(
                action, plan, require_approval, pipeline
            )
        except Exception as e:
            action_log = self._action_executor.handle_failed_action(action, str(e))
            captured_message = ""

        # Only propagate captured_message to user_request for non-MESSAGE actions.
        # MESSAGE action replies belong in the action log (action_log.details),
        # not in the User Request section of the report.
        if captured_message and action.type.upper() != "MESSAGE":
            plan.metadata["user_request"] = captured_message

        should_halt = (
            action_log.status == ActionStatus.FAILURE
            and not action.params.get("allow_failure")
        )
        return action_log, should_halt

    def _dispatch_single_action(
        self, action: Any, plan: Plan, require_approval: bool, pipeline: bool = False
    ) -> tuple[ActionLog, str]:
        """Handles the review and dispatch of a single action."""
        agent_name = plan.metadata.get("Agent") or plan.metadata.get("agent")
        session_root = (
            session_root_from_plan_path(plan.plan_path)
            if plan.is_session and plan.plan_path
            else None
        )
        reviewer_handled = False
        should_dispatch = True
        captured_message = ""

        # Scenario: Communication Turns (MESSAGE) bypass confirmation
        # Single communication actions bypass approval for fluid conversation.
        is_communication_action = plan.is_communication_turn()

        if require_approval and self._plan_reviewer and not is_communication_action:
            should_dispatch, captured_message = self._plan_reviewer.review_action(
                action, len(plan.actions), agent_name=agent_name
            )
            reviewer_handled = True

        if not should_dispatch:
            reason = "User skipped this action in the plan reviewer."
            return (
                self._action_executor.handle_skipped_action(action, reason),
                "",
            )

        if reviewer_handled:
            # Reviewer (TUI) handled approval, execute immediately skipping isolation.
            action_log, dispatch_message = self._action_executor.confirm_and_dispatch(
                action,
                require_approval=False,
                total_actions=len(plan.actions),
                agent_name=agent_name,
                is_session=plan.is_session,
                session_root=session_root,
                skip_isolation=True,
                pipeline=pipeline,
            )
            return action_log, dispatch_message or captured_message

        # Fallback to ActionExecutor interaction if no reviewer is present.
        return self._action_executor.confirm_and_dispatch(
            action,
            require_approval=require_approval,
            total_actions=len(plan.actions),
            agent_name=agent_name,
            is_session=plan.is_session,
            session_root=session_root,
            pipeline=pipeline,
        )

    def _resolve_plan(
        self,
        plan: Optional[Plan],
        plan_content: Optional[str],
        plan_path: Optional[str],
    ) -> tuple[Plan, Optional[str]]:
        """Resolves the plan from content, path, or object, creating a temp file if needed."""
        import tempfile

        if plan:
            return plan, None

        temp_path = None
        if plan_content is not None:
            if not plan_path:
                import os

                fd, temp_path = tempfile.mkstemp(
                    prefix="teddy_manual_plan_", suffix=".md"
                )
                os.close(fd)
                self._file_system_manager.write_file(temp_path, plan_content)
                plan_path = temp_path
            return (
                self._plan_parser.parse(plan_content, plan_path=plan_path),
                temp_path,
            )

        if plan_path is not None:
            content = self._file_system_manager.read_raw_file(plan_path)
            return self._plan_parser.parse(content, plan_path=plan_path), None

        raise ValueError("Must provide either plan, plan_content, or plan_path")

    def _handle_interrupted_execution(
        self, plan: Plan, start_time: datetime, message: Optional[str]
    ) -> ExecutionReport:
        """Generates a report for an execution interrupted by the user."""
        from dataclasses import replace
        from teddy_executor.core.domain.models import RunStatus

        # If a message was captured in the TUI (via 'm' key), propagate it.
        resolved_message = message or plan.metadata.get("user_request")

        # A hand-executed action ran silently inside the reviewer, so its lines
        # are replayed here before the untouched actions are skipped: the quit
        # path must narrate what actually ran, exactly as the batch path does.
        self._emit_preexecuted_console_prelude(plan)

        action_logs = []
        for a in plan.actions:
            if a.executed and a.action_log:
                action_logs.append(a.action_log)
            else:
                action_logs.append(
                    self._action_executor.handle_skipped_action(a, INTERRUPT_REASON)
                )

        # The pressed key travels on the report so the session boundary names the
        # key instead of defaulting to Ctrl+C. The guard is process-global, so the
        # source is consumed here: a leftover press must not label a later one.
        guard = self._interrupt_guard
        if guard is not None and guard.source is not None:
            plan.metadata["interrupt_source"] = guard.source
            guard.clear_source()

        report = self._report_assembler.assemble(
            ReportAssemblyData(
                plan=plan,
                action_logs=action_logs,
                start_time=start_time,
                message=resolved_message,
            )
        )
        return replace(
            report,
            run_summary=replace(report.run_summary, status=RunStatus.INTERRUPTED),
        )

    def _write_execution_started_marker(
        self, plan: Plan, plan_path: Optional[str]
    ) -> None:
        """Records durably that this session turn began executing.

        Written after pre-flight validation and plan review but before the first
        dispatch, so a turn killed mid-execution is distinguishable from a
        never-dispatched one. Only session turns are marked: a stateless run
        leaves no turn directory to recover.
        """
        marker_source = plan.plan_path or plan_path
        assert marker_source, "A session plan must carry a plan path."
        marker_path = (Path(marker_source).parent / EXECUTION_STARTED_MARKER).as_posix()
        self._file_system_manager.write_file(marker_path, "")

    def _validate_or_raise(
        self,
        plan: Plan,
        allowed_actions: Optional[frozenset[str]] = None,
    ) -> None:
        """Run the pre-flight validator and raise on any reported error.

        Extracted so ``execute`` can skip the pass when the caller already
        recorded a passing verdict, without growing ``execute`` past the
        complexity ceiling.
        """
        if allowed_actions is not None:
            validation_errors = self._plan_validator.validate(
                plan, allowed_actions=allowed_actions
            )
        else:
            validation_errors = self._plan_validator.validate(plan)
        if not validation_errors:
            return
        error_msgs = "\n---\n".join(e.message for e in validation_errors)
        raise InvalidPlanError(
            f"Plan failed logical validation:\n{error_msgs}",
            offending_nodes=[
                e.offending_node for e in validation_errors if e.offending_node
            ],
            validation_errors=validation_errors,
        )

    def execute(  # noqa: PLR0913
        self,
        plan: Optional[Plan] = None,
        plan_content: Optional[str] = None,
        plan_path: Optional[str] = None,
        require_approval: bool = True,
        message: Optional[str] = None,
        project_context: Optional[Any] = None,
        pipeline: bool = False,
        *,
        pre_validated: bool = False,
        allowed_actions: Optional[frozenset[str]] = None,
    ) -> ExecutionReport:
        import os

        temp_plan_path = None
        try:
            plan, temp_plan_path = self._resolve_plan(plan, plan_content, plan_path)
            start_time = datetime.now()

            if not pre_validated:
                self._validate_or_raise(plan, allowed_actions=allowed_actions)

            reviewed_plan = self._perform_interactive_review(
                plan, require_approval, project_context=project_context
            )
            if reviewed_plan is None:
                return self._handle_interrupted_execution(plan, start_time, message)

            if reviewed_plan.is_session:
                self._write_execution_started_marker(reviewed_plan, plan_path)

            action_logs = self._process_plan_actions(
                reviewed_plan, require_approval, pipeline
            )
            return self._report_assembler.assemble(
                ReportAssemblyData(
                    plan=reviewed_plan,
                    action_logs=action_logs,
                    start_time=start_time,
                    message=message,
                    is_session=reviewed_plan.is_session,
                )
            )
        finally:
            if temp_plan_path and os.path.exists(temp_plan_path):
                try:
                    os.remove(temp_plan_path)
                except Exception as e:
                    logger.debug(
                        "Failed to clean up temporary plan file %s: %s",
                        temp_plan_path,
                        e,
                    )

    def resume(
        self,
        session_name: str,
        require_approval: bool = True,
        project_context: Optional[Any] = None,
    ) -> tuple[str, Optional[ExecutionReport]]:
        """Stateless orchestrator does not support session resumption."""
        raise NotImplementedError(
            "Session operations are not supported in stateless ExecutionOrchestrator."
        )
