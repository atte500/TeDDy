import logging
from pathlib import Path
from typing import Any, Optional, TYPE_CHECKING

import yaml
from teddy_executor.core.domain.models.execution_report import (
    ActionLog,
    ActionStatus,
    ExecutionReport,
)
from teddy_executor.core.domain.models.exceptions import EmptyModelResponseError
from teddy_executor.core.domain.models.plan import ActionType
from teddy_executor.core.domain.models.report_assembly_data import ReportAssemblyData

from typing import Sequence

from teddy_executor.core.ports.inbound.plan_parser import InvalidPlanError
from teddy_executor.core.ports.inbound.run_plan_use_case import IRunPlanUseCase
from teddy_executor.core.ports.outbound.session_manager import (
    EXECUTION_STARTED_MARKER,
    SessionState,
)
from teddy_executor.core.utils.context_paths import decode_pruned_context
from teddy_executor.core.utils.io import Tee as _Tee
from teddy_executor.core.utils.markdown import embed_in_fence

logger = logging.getLogger(__name__)

# The prompt shown when a resume injects a present-but-blank `-m` and the run is
# interactive. Deliberately distinct from the start-boundary opening prompt:
# the user continues an existing session rather than opening a new one.
_NEXT_INSTRUCTION_PROMPT = "What would you like to do next?"

if TYPE_CHECKING:
    from teddy_executor.core.domain.models.planning_ports import (
        SessionPorts,
    )
    from teddy_executor.core.domain.models.plan import Plan

    _ = SessionPorts


class SessionLifecycleManager:
    """
    Manages the lifecycle of session turns, including finalization,
    resume state machine, and automated re-plan coordination.
    """

    tee_active = False  # Class-level default for mock spec compatibility

    def __init__(self, ports: "SessionPorts"):
        self._session_service = ports.session_service
        self._file_system_manager = ports.file_system_manager
        self._report_formatter = ports.report_formatter
        self._user_interactor = ports.user_interactor
        self._session_planner = ports.session_planner
        self._replanner = ports.replanner
        self._plan_parser = ports.plan_parser
        self._time_service = ports.time_service
        self._report_assembler = ports.report_assembler
        self._system_environment = ports.system_environment
        self.tee_active = False

    def resume(  # noqa: PLR0913
        self,
        session_name: str,
        orchestrator: IRunPlanUseCase,
        require_approval: bool = True,
        project_context: Optional[Any] = None,
        pipeline: bool = False,
        message: Optional[str] = None,
    ) -> tuple[str, Optional[ExecutionReport]]:
        """Implements the 'resume' state machine.

        Returns:
            A tuple (actual_session_name, report). The actual_session_name
            is the name under which the turn was executed, which may differ
            from the input if planning renames the session. A session stays
            in a single folder for its lifetime.
        """
        state, turn_path = self._session_service.get_session_state(session_name)

        if state == SessionState.PENDING_PLAN:
            turn_meta = self._session_service.load_turn_meta(turn_path)
            plan_path = f"{turn_path}/plan.md"
            # Parse the pending plan WITH its path when a reply is injected and
            # reuse the result for both the communication decision and the seed.
            plan = self._parse_pending_plan(turn_path, plan_path, message)
            if not self._should_consume_awaiting_reply(turn_meta, plan):
                # A present-but-blank `-m` asks the human for the next
                # instruction when one is reachable; absent and non-blank
                # messages pass through unchanged. The awaiting-reply
                # short-circuit above stays first, so flagged turns keep their
                # own prompt and never reach this resolution.
                was_blank = message is None or not message.strip()
                message, terminated = self._resolve_blank_message(message, pipeline)
                if terminated:
                    return (session_name, None)
                if was_blank and message and plan is None:
                    # The prompt produced a reply: parse once more so a
                    # MESSAGE-only turn is classified and the seed reaches the
                    # plan. A non-blank unparseable message is never re-parsed.
                    plan = self._parse_pending_plan(turn_path, plan_path, message)
            if self._should_consume_awaiting_reply(turn_meta, plan):
                return self._consume_awaiting_reply(
                    turn_path,
                    turn_meta,
                    session_name,
                    orchestrator,
                    require_approval,
                    project_context=project_context,
                    pipeline=pipeline,
                    message=message,
                    plan=plan,
                )
            interrupted_plan = self._marked_interrupted_plan(turn_path, plan, plan_path)
            if interrupted_plan is not None:
                return self._recover_interrupted_turn(
                    turn_path,
                    interrupted_plan,
                    plan_path,
                    orchestrator,
                    require_approval,
                    project_context=project_context,
                    pipeline=pipeline,
                    message=message,
                )
            if plan is not None:
                plan.metadata["user_request"] = message
                report = orchestrator.execute(
                    plan=plan,
                    plan_path=plan_path,
                    require_approval=require_approval,
                    project_context=project_context,
                    pipeline=pipeline,
                )
            else:
                report = orchestrator.execute(
                    plan_path=plan_path,
                    require_approval=require_approval,
                    project_context=project_context,
                    pipeline=pipeline,
                )
                self._record_reply_on_resumed_turn(turn_path, message)
            return (session_name, report)

        if state in (SessionState.EMPTY, SessionState.COMPLETE_TURN):
            return self._resume_ready_turn(
                session_name,
                state,
                turn_path,
                orchestrator,
                require_approval,
                project_context,
                pipeline,
                message,
            )

        return (session_name, None)

    def _marked_interrupted_plan(
        self, turn_path: str, plan: Optional["Plan"], plan_path: str
    ) -> Optional["Plan"]:
        """Returns the abandoned plan when a hard-killed turn must be recovered.

        A turn that began executing (``execution.started`` present) but never
        finalized carries no report, so replaying its plan would re-apply
        already-applied actions. Recovery applies only to a non-communication
        plan: a MESSAGE-only turn keeps today's re-dispatch so the message
        re-collects the reply. The plan is reused when the caller already
        parsed it (``-m`` resume) and parsed here for classification on a bare
        resume; an unparseable plan returns ``None`` so the caller falls
        through to the established ``execute -> InvalidPlanError ->
        trigger_replan`` funnel rather than swallowing the failure.
        """
        marker_path = (Path(plan_path).parent / EXECUTION_STARTED_MARKER).as_posix()
        if not self._file_system_manager.path_exists(marker_path):
            return None
        interrupted_plan = plan
        if interrupted_plan is None:
            try:
                interrupted_plan = self._parse_awaiting_plan(
                    turn_path, plan_path=plan_path
                )
            except InvalidPlanError:
                logger.debug(
                    "Marked pending plan at %s is unparseable; falling back to "
                    "the re-execute path.",
                    plan_path,
                )
                return None
        if interrupted_plan.is_communication_turn():
            return None
        return interrupted_plan

    def _resume_ready_turn(  # noqa: PLR0913  # threads the resume state-machine inputs
        self,
        session_name: str,
        state: SessionState,
        turn_path: str,
        orchestrator: IRunPlanUseCase,
        require_approval: bool,
        project_context: Optional[Any],
        pipeline: bool,
        message: Optional[str],
    ) -> tuple[str, Optional[ExecutionReport]]:
        """Drive resume for an EMPTY or COMPLETE_TURN session ready to plan.

        A present-but-blank message is resolved first (prompted when a human is
        reachable, an empty reply terminates; otherwise it normalizes to
        absent). An EMPTY turn appends the message to the initial request or the
        previous report, then plans in place. A COMPLETE_TURN turn appends a
        ``## User Request`` section, transitions to the next turn, then plans.
        """
        message, terminated = self._resolve_blank_message(message, pipeline)
        if terminated:
            return (session_name, None)
        if state == SessionState.EMPTY:
            if message:
                if Path(turn_path).name == "01":
                    self._append_to_initial_request(turn_path, message)
                else:
                    self._append_message_to_previous_turn(turn_path, message)
            return self._handle_planning_and_execution(
                turn_path,
                orchestrator,
                require_approval,
                project_context=project_context,
                pipeline=pipeline,
                message=message,
            )
        if message:
            self._append_user_request(turn_path, message)
        next_turn_dir = self._session_service.transition_to_next_turn(
            plan_path=f"{turn_path}/plan.md"
        )
        return self._handle_planning_and_execution(
            next_turn_dir,
            orchestrator,
            require_approval,
            project_context=project_context,
            pipeline=pipeline,
            message=message,
        )

    def _can_prompt_user(self, pipeline: bool) -> bool:
        """Reports whether a human is reachable to answer a prompt.

        User presence means a terminal is attached to stdin and the run is not
        a pipeline. It is deliberately NOT the action-approval ``require_approval``
        flag, which is False whenever ``yolo_default`` is set even though a
        human is sitting at the terminal. Action approval keeps reading
        ``require_approval``; only prompt decisions read this. A pipeline run never
        prompts, so it needs no terminal port at all.
        """
        if pipeline:
            return False
        assert self._system_environment is not None, (
            "SessionPorts.system_environment must be injected to prompt the user."
        )
        return self._system_environment.isatty()

    def _resolve_blank_message(
        self, message: Optional[str], pipeline: bool
    ) -> tuple[Optional[str], bool]:
        """Resolve a present-but-blank message in the EMPTY/COMPLETE_TURN branches.

        A blank ``-m`` must not seed a turn with no real instruction. When a
        human is reachable, the user is prompted for the next instruction and
        an empty reply terminates the session (abort idiom, reported by
        ``True``). Otherwise there is nobody to ask, so the message normalizes
        to absent. A present-and-non-blank or absent message passes through.
        """
        if message is None or message.strip():
            return message, False
        if not self._can_prompt_user(pipeline):
            return None, False
        reply = self._user_interactor.ask_question(_NEXT_INSTRUCTION_PROMPT)
        if not reply or not reply.strip():
            return None, True
        return reply, False

    def _parse_pending_plan(
        self, turn_path: str, plan_path: str, message: Optional[str]
    ) -> Optional["Plan"]:
        """Parses the pending plan ONCE (WITH its path) when a reply is injected.

        The single parsed plan is reused for BOTH the communication decision
        (`_should_consume_awaiting_reply`) and the reply seed, so ``plan.md``
        is parsed at most once on the resume path. Parsing WITH ``plan_path``
        preserves ``Plan.is_session`` / ``Plan.plan_path`` —
        ``execute(plan=...)`` short-circuits re-resolution from the path.
        Returns ``None`` when no reply is injected (the await short-circuit
        and bare re-execute paths then parse lazily or not at all) or when
        the plan is unparseable, so the caller falls back to the bare
        re-execute path.
        """
        if not message:
            return None
        try:
            return self._parse_awaiting_plan(turn_path, plan_path=plan_path)
        except InvalidPlanError:
            logger.debug(
                "Pending plan at %s is unparseable; falling back to the "
                "re-execute path.",
                plan_path,
            )
            return None

    def _should_consume_awaiting_reply(
        self, turn_meta: dict[str, Any], plan: Optional["Plan"]
    ) -> bool:
        """Reports whether the pending turn's reply must be consumed.

        A reply is consumed when the turn carries the ``awaiting_reply``
        flag (pipeline stop) or when the parsed pending plan is a MESSAGE-
        only communication turn (an interactively-interrupted communication
        turn lacks the flag but is semantically awaiting a reply). A plain
        pending action turn — or a plan that failed to parse — falls through
        to re-execution.
        """
        return bool(turn_meta.get("awaiting_reply")) or (
            plan is not None and plan.is_communication_turn()
        )

    def _record_reply_on_resumed_turn(
        self, turn_path: str, message: Optional[str]
    ) -> None:
        """Records an injected reply on a re-executed pending turn's report.

        The pending plan was unparseable, so the reply reached neither
        ``plan.metadata["user_request"]`` nor the structural-failure report
        the replan wrote. That report exists once ``execute`` returns (the
        replan finalizes the turn synchronously), so append the smart-fenced
        ``## User Request`` section and re-run preservation to admit the
        turn to the prune-exempt ``session.context`` -- the pair the
        ``EMPTY`` branch already uses.

        A bare re-execute (no reply) and a missing report (execution aborted
        before finalization) are both no-ops, so the bare path stays
        byte-identical.
        """
        if not message:
            return
        report_path = self._session_service.to_root_relative(
            Path(turn_path), "report.md"
        )
        if not self._file_system_manager.path_exists(report_path):
            return
        self._append_user_request(turn_path, message)
        self._session_service.preserve_turn_in_session_context(Path(turn_path))

    def _append_message_to_previous_turn(self, turn_path: str, message: str) -> None:
        """Appends the injected reply to the previous turn's report if present.

        The EMPTY state's turn is the successor pre-created by the previous
        turn's finalization; the injected reply is appended to that previous
        turn's report when it exists. Turn ``01`` (or a missing report) is a
        no-op — planning still carries the message.
        """
        turn_name = Path(turn_path).name
        if not turn_name.isdigit():
            return
        parent = Path(turn_path).parent
        prev_turn = str(parent / f"{int(turn_name) - 1:02d}")
        prev_report = self._session_service.to_root_relative(
            Path(prev_turn), "report.md"
        )
        if self._file_system_manager.path_exists(prev_report):
            self._append_user_request(prev_turn, message)
            # The augmented predecessor turn's OWN preservation decision ran
            # at its finalize (inside transition_to_next_turn), BEFORE this
            # append -- so the freshly-written `## User Request` is not yet
            # reflected in session.context. Re-evaluate preservation so the
            # injected request is admitted to the prune-exempt session scope
            # (mirrors transition_to_next_turn's preservation arm).
            self._session_service.preserve_turn_in_session_context(Path(prev_turn))

    def _append_to_initial_request(self, turn_path: str, message: str) -> None:
        """Appends the injected reply to the session's `initial_request.md`.

        The pre-first-plan EMPTY state's turn is turn 01, which has NO
        predecessor report -- so `_append_message_to_previous_turn` is a hard
        no-op there. `initial_request.md` is the durable artifact seeded into
        `session.context` at session creation and consumed to generate the
        first plan, so the injected message is appended as plain text
        immediately after the initial request.
        """
        request_path = self._session_service.to_root_relative(
            Path(turn_path).parent, "initial_request.md"
        )
        if not self._file_system_manager.path_exists(request_path):
            return
        content = str(self._file_system_manager.read_file(request_path)).rstrip("\n")
        content += f"\n{message}\n"
        self._file_system_manager.write_file(request_path, content)

    def _append_user_request(self, turn_path: str, message: str) -> None:
        """Appends a smart-fenced `## User Request` section to the turn report.

        Mirrors the execution_report.md.j2 User Request format (heading +
        smart-fenced codeblock whose opening fence carries the "text"
        language suffix and whose closing fence is bare) so session_service's
        `^## User Request` detection regex recognizes the turn as a
        user-request turn.
        """
        report_path = self._session_service.to_root_relative(
            Path(turn_path), "report.md"
        )
        assert self._file_system_manager.path_exists(report_path), (
            f"Cannot append user request: report not found at {report_path}"
        )
        content = str(self._file_system_manager.read_file(report_path)).rstrip("\n")
        content += f"\n\n## User Request\n{embed_in_fence(message, 'text')}\n"
        self._file_system_manager.write_file(report_path, content)

    def _consume_awaiting_reply(  # noqa: PLR0913
        self,
        turn_path: str,
        turn_meta: dict[str, Any],
        session_name: str,
        orchestrator: IRunPlanUseCase,
        require_approval: bool,
        project_context: Optional[Any] = None,
        pipeline: bool = False,
        message: Optional[str] = None,
        plan: Optional["Plan"] = None,
    ) -> tuple[str, Optional[ExecutionReport]]:
        """Consumes an awaiting-reply turn without re-executing its plan.

        A pipeline MESSAGE turn stops before finalization (plan.md present,
        no report.md, awaiting_reply flagged). The user's reply — injected
        via `resume -m` or prompted interactively (mirroring the abort
        flow) — drives the next turn's planning; the awaiting_reply flag is
        cleared on consumption via load-modify-save.
        """
        reply = message
        if not reply and self._can_prompt_user(pipeline):
            reply = self._user_interactor.ask_question(
                "The agent is awaiting your reply. How do you want to proceed?"
            )
            if not reply:
                # Empty reply terminates the session (abort-flow idiom);
                # the awaiting state is preserved (flag NOT cleared).
                return (session_name, None)
        if not reply and pipeline:
            # Case 2 stop-again: re-print the agent's MESSAGE and exit,
            # preserving the awaiting state (no meta mutation, no
            # finalization, no next turn) so a later `resume -p -m` can
            # inject the reply. The re-print reuses the SAME shared
            # rendering as the pipeline-start path (status header + CYAN
            # framing + body) so the two presentations match
            # (Bug 54 / defect 4a).
            from teddy_executor.core.services.session_orchestrator import (
                _print_header_bar,
                _print_agent_message,
            )

            if plan is None:
                plan = self._parse_awaiting_plan(turn_path)
            report = self._synthesize_message_report(turn_path, plan=plan)
            message_logs = [
                log for log in report.action_logs if log.action_type == "MESSAGE"
            ]
            assert message_logs, (
                "Synthesized message report must carry a MESSAGE action log."
            )
            content = str(message_logs[0].params.get("content", ""))
            _print_header_bar(plan, True)
            turn_agent_name = turn_meta.get("agent_name")
            _print_agent_message(
                content,
                agent_name=(
                    turn_agent_name
                    if isinstance(turn_agent_name, str) and turn_agent_name.strip()
                    else None
                ),
            )
            return (session_name, report)
        if not reply:
            self._user_interactor.display_message(
                "This session is awaiting your reply. Re-run interactively "
                "or inject one with: teddy resume -m '<your reply>'"
            )
            return (session_name, None)
        consumed_meta = {
            key: value for key, value in turn_meta.items() if key != "awaiting_reply"
        }
        self._session_service.save_turn_meta(turn_path, consumed_meta)
        report = self._synthesize_message_report(turn_path, reply=reply, plan=plan)
        next_turn_dir = self.finalize_turn(f"{turn_path}/plan.md", report)
        return self._handle_planning_and_execution(
            next_turn_dir,
            orchestrator,
            require_approval,
            project_context=project_context,
            pipeline=pipeline,
            message=reply,
        )

    def _recover_interrupted_turn(  # noqa: PLR0913  # resume state-machine inputs
        self,
        turn_path: str,
        plan: "Plan",
        plan_path: str,
        orchestrator: IRunPlanUseCase,
        require_approval: bool,
        project_context: Optional[Any] = None,
        pipeline: bool = False,
        message: Optional[str] = None,
    ) -> tuple[str, Optional[ExecutionReport]]:
        """Finalizes a hard-killed turn as INTERRUPTED, then plans the next turn.

        The abandoned plan is never re-executed: the synthesized INTERRUPTED
        report finalizes the turn (writing ``report.md`` and creating the
        successor), and planning then runs from scratch against the observed
        workspace so the fresh plan sees the already-mutated files. A reply,
        when present, is carried into the interrupted report's ``## User
        Request`` and seeds the successor's planning -- the same tail shape
        ``_consume_awaiting_reply`` uses.
        """
        report = self._synthesize_interrupted_report(plan, message=message)
        next_turn_dir = self.finalize_turn(plan_path, report, plan=plan)
        return self._handle_planning_and_execution(
            next_turn_dir,
            orchestrator,
            require_approval,
            project_context=project_context,
            pipeline=pipeline,
            message=message,
        )

    def _parse_awaiting_plan(
        self, turn_path: str, plan_path: Optional[str] = None
    ) -> "Plan":
        """Parse the interrupted turn's plan.md.

        A pipeline MESSAGE turn stops before finalization; its plan is
        re-parsed on consumption for BOTH the report synthesis and, on the
        stop-again path, the status header. Shared by the consumption
        branches so plan.md is parsed exactly once per resume.

        When ``plan_path`` is supplied it is forwarded to the parser so
        ``Plan.plan_path``/``Plan.is_session`` survive a parse whose result
        is later handed to ``orchestrator.execute(plan=...)`` (which
        short-circuits re-resolution from the path). Existing callers omit
        it and keep the original path-less behaviour byte-identical.
        """
        assert self._plan_parser is not None, (
            "SessionPorts.plan_parser must be injected to synthesize the "
            "awaiting-reply turn's report."
        )
        content = str(self._file_system_manager.read_raw_file(f"{turn_path}/plan.md"))
        if plan_path is None:
            return self._plan_parser.parse(content)
        return self._plan_parser.parse(content, plan_path=plan_path)

    def _synthesize_message_report(
        self,
        turn_path: str,
        reply: Optional[str] = None,
        plan: Optional["Plan"] = None,
    ) -> ExecutionReport:
        """Synthesizes the standard message-turn report from the interrupted plan.

        A pipeline MESSAGE turn stops before finalization, so its report is
        reconstructed from plan.md on consumption: the plan is parsed via
        the injected IPlanParser (or supplied by the caller to avoid a
        second parse), the MESSAGE action's content becomes the report's
        single MESSAGE action log, and the injected
        IExecutionReportAssembler builds the report from that plan and log
        (the injected ITimeService supplies the start timestamp). The
        standard message-turn shape is therefore guaranteed by the SAME
        assembler every other finalized turn uses (NO ## User Request
        section: the consumption path never appends; the interrupted turn
        has no prior report).

        Canonical `details` semantics: a MESSAGE ActionLog's `details` holds
        the USER's reply (rendered under `## User Reply`), while the
        agent's own text lives in `params["content"]` (render-ignored). The
        injected `reply` is therefore stored in `details`; the stop-again
        path passes none (no user reply yet, `details` stays empty so the
        agent's message is never mislabeled as the user's reply).
        """
        assert self._time_service is not None, (
            "SessionPorts.time_service must be injected to synthesize the "
            "awaiting-reply turn's report."
        )
        assert self._report_assembler is not None, (
            "SessionPorts.report_assembler must be injected to synthesize the "
            "awaiting-reply turn's report."
        )
        if plan is None:
            plan = self._parse_awaiting_plan(turn_path)
        plan_path = f"{turn_path}/plan.md"
        message_actions = [
            action for action in plan.actions if action.type == ActionType.MESSAGE
        ]
        assert message_actions, (
            f"Awaiting-reply turn's plan at {plan_path} must contain a MESSAGE action."
        )
        content = str(message_actions[0].params.get("content", ""))
        timestamp = self._time_service.now_utc()
        return self._report_assembler.assemble(
            ReportAssemblyData(
                plan=plan,
                action_logs=[
                    ActionLog(
                        status=ActionStatus.SUCCESS,
                        action_type="MESSAGE",
                        params={"content": content},
                        details=reply,
                    )
                ],
                start_time=timestamp,
            )
        )

    def _synthesize_interrupted_report(
        self, plan: "Plan", message: Optional[str] = None
    ) -> ExecutionReport:
        """Synthesizes an INTERRUPTED report for a hard-killed session turn.

        A hard kill runs no drain and writes no report, so the turn's outcome
        is unobservable. Every planned action is therefore recorded as
        INTERRUPTED with an explicit "outcome not recorded" note, so a reader
        (and the preservation decision) can tell the turn was abandoned
        mid-flight rather than completed. The injected ``message`` becomes the
        report's ``## User Request`` so the resume reply is preserved on the
        finalized turn; without one the turn follows normal action-turn
        behavior.
        """
        assert self._time_service is not None, (
            "SessionPorts.time_service must be injected to synthesize the "
            "interrupted turn's report."
        )
        assert self._report_assembler is not None, (
            "SessionPorts.report_assembler must be injected to synthesize the "
            "interrupted turn's report."
        )
        action_logs = []
        for action in plan.actions:
            params = dict(action.params)
            if action.description:
                params["Description"] = action.description
            action_logs.append(
                ActionLog(
                    status=ActionStatus.INTERRUPTED,
                    action_type=str(getattr(action.type, "value", action.type)),
                    params=params,
                    details=(
                        "Outcome not recorded: the running process was "
                        "terminated ungracefully; this action may or may not "
                        "have applied."
                    ),
                )
            )
        return self._report_assembler.assemble(
            ReportAssemblyData(
                plan=plan,
                action_logs=action_logs,
                start_time=self._time_service.now_utc(),
                message=message,
                is_session=True,
            )
        )

    def _install_history_log_tee(self, turn_dir: str) -> Optional[Any]:
        """Install the history.log Tee, returning it or ``None`` when unavailable.

        Extracted from the turn handler so that method stays within the
        complexity budget while the held wait region's exception guard lives
        there. A Tee already active (installed by an outer caller) is left
        untouched and yields ``None``, mirroring the prior inline behavior; an
        installation failure is logged and also yields ``None``.
        """
        if self.tee_active:
            return None
        try:
            log_path = str(Path(turn_dir).parent / "history.log")
            # Defensive guard: never write history.log to project root
            resolved = str(Path(log_path).resolve())
            project_root = str(Path.cwd().resolve())
            if resolved.rstrip("/") == project_root.rstrip("/"):
                safe_dir = str(Path(turn_dir).parent.parent / ".tmp")
                self._file_system_manager.create_directory(safe_dir)
                log_path = str(Path(safe_dir) / "history.log")
            log_file = self._file_system_manager.open_file_for_append(log_path)
            tee = _Tee(log_file)
            tee.__enter__()
            self.tee_active = True
            return tee
        except Exception:
            logger.warning("Failed to install Tee in lifecycle manager")
            return None

    def _handle_planning_and_execution(  # noqa: PLR0913
        self,
        turn_dir: str,
        orchestrator: IRunPlanUseCase,
        require_approval: bool,
        project_context: Optional[Any] = None,
        pipeline: bool = False,
        message: Optional[str] = None,
    ) -> tuple[str, Optional[ExecutionReport]]:
        """Triggers planning for a turn and then executes the resulting plan.

        An injected message (resume -m / prompted reply) is threaded into
        trigger_new_plan so planning skips the interactive prompt.

        Tee is installed before planning to capture all output (turn headers,
        metadata, planning logs) into history.log. The installation is guarded
        by tee_active to prevent double installation.

        Returns:
            A tuple (actual_session_name, report). The actual_session_name
            is the session name returned by trigger_new_plan, which may
            differ from the original if planning renames the session.
        """
        # Install Tee to capture planning output before trigger_new_plan
        tee = self._install_history_log_tee(turn_dir)

        try:
            # Print initial request before turn header (before planning).
            # Turn 01 is covered by the initial-request echo (the injected
            # message is appended to initial_request.md); every later turn
            # echoes the injected `resume -m` message directly so resuming
            # gives the same visible confirmation as starting.
            from teddy_executor.core.services.session_orchestrator import (
                _print_initial_request,
            )
            from teddy_executor.core.utils.terminal import emit_user_message

            if Path(turn_dir).name == "01":
                _print_initial_request(None, True, plan_path=Path(turn_dir).as_posix())
            elif message and message.strip():
                emit_user_message(message)
            new_name, gathered_context = self._session_planner.trigger_new_plan(
                turn_dir, message=message
            )
            if not new_name or new_name == "CANCELLED":
                return (turn_dir, None)
            _, actual_turn_path = self._session_service.get_session_state(new_name)
            report = orchestrator.execute(
                plan_path=f"{actual_turn_path}/plan.md",
                require_approval=require_approval,
                project_context=(
                    gathered_context
                    if gathered_context is not None
                    else project_context
                ),
                pipeline=pipeline,
            )
            return (new_name, report)
        except EmptyModelResponseError as err:
            # An empty completion is a validation failure like any other: the
            # shared replan seam records the failed turn with the canonical
            # hint, persists its cost, and plans the next turn so the loop
            # continues.
            self._user_interactor.end_waiting()
            report = self.trigger_replan(
                plan_path=(Path(turn_dir) / "plan.md").as_posix(),
                errors=[str(err)],
                original_plan_content="",
                title="Empty Model Response",
                is_session=True,
            )
            return (Path(turn_dir).parent.name, report)
        except BaseException:
            # A held wait region opened during planning must never leak if
            # planning or execution raises before the orchestrator erases it at
            # the start of execute. Idempotent: an already-closed region is a
            # no-op.
            self._user_interactor.end_waiting()
            raise
        finally:
            self.tee_active = False
            if tee is not None:
                try:
                    tee.__exit__(None, None, None)
                except Exception:
                    logger.exception("Failed to clean up Tee in lifecycle manager")

    def trigger_replan(  # noqa: PLR0913
        self,
        plan_path: str,
        errors: list[str],
        original_plan_content: str,
        title: str = "Unknown Plan",
        rationale: str = "Structural Error",
        failed_resources: Optional[dict[str, str]] = None,
        is_session: bool = False,
        validation_ast: Optional[str] = None,
        original_actions: Optional[Sequence[Any]] = None,
        plan: Optional["Plan"] = None,
    ) -> ExecutionReport:
        """Triggers the Automated Re-plan Loop."""
        self._user_interactor.display_message(
            "[yellow]Validation failed... replanning[/yellow]"
        )
        report = self._replanner.build_failure_report(
            errors,
            title,
            rationale,
            failed_resources or {},
            validation_ast=validation_ast,
            original_actions=original_actions,
            is_session=is_session,
        )
        next_turn_dir = self.finalize_turn(
            plan_path, report, is_validation_failure=True, plan=plan
        )

        self._replanner.trigger_replan_turn(next_turn_dir)
        return report

    def persist_report(self, plan_path: str, report: ExecutionReport) -> None:
        """Writes the turn's ``report.md`` and clears the in-flight marker.

        The persistence half of ``finalize_turn``, exposed on its own because an
        interrupt that ends the session must record what ran without creating a
        successor turn. It is called only for a turn that executed something: a
        turn that ran nothing keeps its reviewed plan and gains no report, so
        resume re-presents that plan instead of consuming the turn.
        """
        turn_dir = Path(plan_path).parent

        formatted_report = self._report_formatter.format(report)
        # Use root-relative path for report persistence to ensure context discovery
        report_file_path = self._session_service.to_root_relative(turn_dir, "report.md")
        self._file_system_manager.write_file(report_file_path, formatted_report)

        # Clear the in-flight marker only AFTER the report exists: the marker
        # tells a mid-execution kill from a never-dispatched turn, and the
        # report now answers that for good. A kill between the two writes
        # leaves a stale marker that no resume path reads, because
        # get_session_state resolves COMPLETE_TURN from report.md first.
        self.clear_execution_marker(plan_path)

    def _execution_marker_path(self, plan_path: str) -> str:
        """The turn-scoped ``execution.started`` marker path for a plan."""
        return (Path(plan_path).parent / EXECUTION_STARTED_MARKER).as_posix()

    def clear_execution_marker(self, plan_path: str) -> None:
        """Removes the turn's in-flight marker, tolerating its absence.

        Exposed on its own because a turn that ran nothing and was abandoned
        records no report yet must still drop the marker: a survivor outranks
        the pending plan and would send resume into hard-kill recovery,
        finalizing exactly the turn the quit gate left open. Idempotent and
        absent-tolerant, because a plan rejected by pre-flight validation, or
        a quit before dispatch, never marked its turn at all.
        """
        marker_path = self._execution_marker_path(plan_path)
        if self._file_system_manager.path_exists(marker_path):
            self._file_system_manager.remove_path(marker_path)

    def finalize_turn(
        self,
        plan_path: str,
        report: ExecutionReport,
        is_validation_failure: bool = False,
        plan: Optional[Any] = None,
    ) -> str:
        """Persists the report, then transitions to the next turn."""
        self.persist_report(plan_path, report)

        turn_dir = Path(plan_path).parent
        meta_path = turn_dir / "meta.yaml"

        # Read current cost from meta.yaml
        turn_cost = 0.0
        if self._file_system_manager.path_exists(str(meta_path)):
            meta_content = self._file_system_manager.read_file(str(meta_path))
            meta_loaded = yaml.safe_load(str(meta_content))
            meta = meta_loaded if isinstance(meta_loaded, dict) else {}
            turn_cost = meta.get("turn_cost", 0.0)

        # Extract manual pruning paths from plan metadata
        pruned_paths: list[str] = []
        if plan:
            pruned_paths = decode_pruned_context(
                plan.metadata.get("pruned_context", "")
            )

        return self._session_service.transition_to_next_turn(
            plan_path=plan_path,
            execution_report=report,
            turn_cost=turn_cost,
            is_validation_failure=is_validation_failure,
            pruned_paths=pruned_paths,
        )
