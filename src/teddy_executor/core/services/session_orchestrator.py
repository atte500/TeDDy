import logging
import re
from dataclasses import is_dataclass, replace
from pathlib import Path
from typing import Any, Optional, cast

from teddy_executor.core.domain.models.config_schema import (
    resolve_agent_llm_overrides,
    resolve_effective_model,
)
from teddy_executor.core.domain.models.execution_report import (
    ExecutionReport,
)
from teddy_executor.core.services.parser_reporting import (
    format_hybrid_ast_view,
)
from teddy_executor.core.domain.models.plan import Plan
from teddy_executor.core.ports.inbound.run_plan_use_case import IRunPlanUseCase
from teddy_executor.core.ports.outbound.file_system_manager import IFileSystemManager
from teddy_executor.core.services.session_replanner import SessionReplanner
from teddy_executor.core.utils.action_modes import (
    allowed_actions_for,
    resolve_action_mode,
)
from teddy_executor.core.utils.context_paths import encode_pruned_context
from teddy_executor.core.utils.io import Tee as _Tee
from teddy_executor.core.utils.money import resolve_session_cost
from teddy_executor.core.utils.paths import session_root_from_plan_path
from teddy_executor.core.utils.session_notices import format_termination_notice
from teddy_executor.core.utils.string import canonical_agent_name
from teddy_executor.core.utils.terminal import emit_user_message
from teddy_executor.core.utils.message_renderer import (
    inline_code_theme,
    render_message_body,
)
from rich.console import Console
import typer

logger = logging.getLogger(__name__)


_H1_TITLE_PATTERN = re.compile(r"^[ \t]*#(?!#)[ \t]*(\S.*?)[ \t]*$", re.MULTILINE)


def _extract_plan_title(content: Optional[str]) -> Optional[str]:
    """Return the first Level 1 heading text from raw plan content, if any."""
    if not content:
        return None
    match = _H1_TITLE_PATTERN.search(content)
    if not match:
        return None
    title = match.group(1).strip()
    return title or None


def _extract_status_emoji(raw_status: str) -> str:
    """Extract the first status emoji (🟢, 🟡, 🔴) from a status string."""
    for emoji in ("🟢", "🟡", "🔴"):
        if emoji in raw_status:
            return emoji
    return ""


def _resolve_canonical_persona(
    project_context: Optional[Any], plan: Optional[Plan]
) -> Optional[str]:
    """Resolve the persona that authored the turn, canonicalized for display.

    The turn's ``meta.yaml`` identity is canonical and authoritative, so
    ``project_context.agent_name`` wins when it names a real persona. The
    plan's model-authored ``- **Agent:**`` header is only a stateless
    fallback: a persona prompt may state a role that resolves no prompt or
    overlay, so the header is used verbatim and never trusted over the
    canonical record. An absent, blank, or ``Unknown`` identity falls through
    the chain, and a non-string identity (an unstubbed double) is ignored so
    no double ever leaks into ``plan.metadata``.
    """
    context_name = (
        getattr(project_context, "agent_name", None)
        if project_context is not None
        else None
    )
    if isinstance(context_name, str):
        candidate = context_name.strip()
        if candidate and candidate != "Unknown":
            return canonical_agent_name(candidate)
    metadata = getattr(plan, "metadata", None) if plan is not None else None
    if isinstance(metadata, dict):
        header = metadata.get("Agent")
        if isinstance(header, str) and header.strip():
            return header.strip()
    return None


def _print_initial_request(
    message: Optional[str], is_session: bool, plan_path: Optional[str] = None
) -> None:
    """Print the initial user request before the turn header.

    If message is not provided (None) and plan_path is set, falls back to
    reading '<session_root>/initial_request.md' from the filesystem.

    Only prints when is_session=True and message is non-empty.
    Output::
        User Message:
        {content}
        (blank line separator)
    """
    if not is_session:
        return
    # Resolve message from file if not provided
    if not message or not message.strip():
        if plan_path:
            try:
                import_path = Path(plan_path).parent / "initial_request.md"
                if import_path.exists():
                    content = import_path.read_text(encoding="utf-8").strip()
                    if content:
                        message = content
            except (OSError, UnicodeDecodeError) as exc:
                logger.debug(
                    "Could not read initial_request.md for %s: %s", plan_path, exc
                )
    if not message or not message.strip():
        return
    emit_user_message(message)


def _print_header_bar(plan: Any, is_session: bool) -> None:
    """Print the plan status emoji and title after telemetry, before actions.

    Only prints when is_session=True.
    Output: {emoji} {title}  (no blank lines around it)
    """
    if not is_session:
        return
    # Guard against mock objects or non-standard plan-like objects
    metadata = getattr(plan, "metadata", {})
    if not isinstance(metadata, dict):
        metadata = {}
    raw_status = metadata.get("Status") or metadata.get("status") or ""
    emoji = _extract_status_emoji(raw_status)
    title = getattr(plan, "title", None)
    if not isinstance(title, str):
        title = ""
    parts = [p for p in [emoji, title] if p]
    if parts:
        typer.secho(" ".join(parts))


def _print_agent_message(
    content: str,
    console: Optional[Console] = None,
    agent_name: Optional[str] = None,
) -> None:
    """Print the agent's MESSAGE under the shared persona framing.

    Renders a blank separator, the CYAN `--- MESSAGE from <Persona> ---`
    framing, a blank line, then the message body. ``agent_name`` names the
    persona that authored the message and is canonicalized for display
    (``developer`` -> ``Developer``); an absent or blank name falls back to
    the product name ``TeDDy``, which is rendered verbatim (never capitalized
    to ``Teddy``). This is the single source of truth shared by the
    pipeline-start MESSAGE print (`SessionOrchestrator.execute`) and the
    `resume -p` stop-again re-print
    (`SessionLifecycleManager._consume_awaiting_reply`), so the two
    presentations stay byte-identical (Bug 54 / defect 4a).

    On a terminal the body is rendered for display; otherwise the raw
    Markdown is emitted unchanged so pipeline and redirected output stay
    byte-identical. ``console`` is an injection seam for tests, because the
    CLI runs under a non-TTY capture and cannot exercise the formatted path
    through the real entry point.
    """
    supplied_name = agent_name.strip() if agent_name else ""
    display_name = canonical_agent_name(supplied_name) if supplied_name else "TeDDy"
    typer.secho("")
    typer.secho(f"--- MESSAGE from {display_name} ---", fg=typer.colors.CYAN)
    typer.secho("")
    active = console if console is not None else Console(theme=inline_code_theme())
    if active.is_terminal:
        render_message_body(content, active)
    else:
        typer.secho(content)


def _print_user_message(
    message: Optional[str],
    is_session: bool,
    plan: Optional[Any] = None,
    action_logs: Optional[list] = None,
) -> None:
    """Print the user message after all actions execute.

    Priority order:
    1. Direct `message` parameter (from TUI `m` input).
    2. `plan.metadata["user_request"]` (for non-MESSAGE action replies).
    3. MESSAGE action replies from `action_logs` (for MESSAGE action responses).

    Only prints when is_session=True and message is non-empty.
    Output::
        (blank line)
        User Message:
        {content}
        (trailing newline)
    """
    if not is_session:
        return

    # Priority 1: Direct message parameter
    # Priority 2: plan.metadata["user_request"] (non-MESSAGE actions, TUI 'm' input)
    if not message or not message.strip():
        if plan:
            meta_msg = getattr(plan, "metadata", {}).get("user_request") or ""
            if meta_msg.strip():
                message = meta_msg.strip()

    # Priority 3: Fallback to MESSAGE action replies from action_logs
    # When Bug 16 prevents MESSAGE replies from being stored in
    # plan.metadata["user_request"], we still want to print them to
    # terminal by reading directly from the action logs.
    if (not message or not message.strip()) and action_logs:
        for log in action_logs:
            log_type = getattr(log, "action_type", "") or ""
            log_details = getattr(log, "details", "") or ""
            if log_type.upper() == "MESSAGE" and log_details.strip():
                message = log_details.strip()
                break  # Use the last MESSAGE action's reply

    if not message or not message.strip():
        return

    emit_user_message(message)


class SessionOrchestrator(IRunPlanUseCase):
    """
    A wrapper service implementing the 'Turn Transition Algorithm'
    around the base execution logic.
    """

    def __init__(  # noqa: PLR0913
        self,
        execution_orchestrator,
        session_service,
        file_system_manager: IFileSystemManager,
        plan_validator,
        plan_parser,
        user_interactor,
        lifecycle_manager,
        replanner: SessionReplanner,
        context_service,
        config_service,
        llm_client,
        prompt_manager,
        pruning_service=None,
        system_environment=None,
    ):
        self._execution_orchestrator = execution_orchestrator
        self._session_service = session_service
        self._file_system_manager = file_system_manager
        self._plan_validator = plan_validator
        self._plan_parser = plan_parser
        self._user_interactor = user_interactor
        self._lifecycle_manager = lifecycle_manager
        self._replanner = replanner
        self._context_service = context_service
        self._config_service = config_service
        self._llm_client = llm_client
        self._prompt_manager = prompt_manager
        self._pruning_service = pruning_service
        self._system_environment = system_environment

    def resume(
        self,
        session_name: str,
        require_approval: bool = True,
        project_context: Optional[Any] = None,
        pipeline: bool = False,
        message: Optional[str] = None,
    ):
        """
        Implements the 'resume' state machine.
        """
        return self._lifecycle_manager.resume(
            session_name,
            self,
            require_approval,
            project_context=project_context,
            message=message,
            pipeline=pipeline,
        )

    def execute(  # noqa: PLR0913, PLR0915, PLR0912, C901
        self,
        plan: Optional[Plan] = None,
        plan_content: Optional[str] = None,
        plan_path: Optional[str] = None,
        require_approval: bool = True,
        message: Optional[str] = None,
        project_context: Optional[Any] = None,
        pipeline: bool = False,
        allowed_actions: Optional[frozenset[str]] = None,
    ) -> ExecutionReport:
        # Empty message signals session termination (no report.md created).
        if message is not None and not message.strip():
            return None  # type: ignore

        # 0. Detect Session Mode (requires plan_path and meta.yaml)
        is_session = self._is_session_mode(plan_path)

        # Install Tee for history.log capture (guarded: skip if lifecycle manager already installed)
        _tee = None
        if is_session and plan_path and not self._lifecycle_manager.tee_active:
            try:
                _log_path = str(Path(plan_path).parent.parent / "history.log")
                # Defensive guard: ensure history.log is never written to project root.
                # If resolved path equals project root or CWD, redirect to .tmp/.
                _resolved = str(Path(_log_path).resolve())
                _project_root = str(Path.cwd().resolve())
                if _resolved.rstrip("/") == _project_root.rstrip("/"):
                    _safe_dir = str(Path(plan_path).parent.parent / ".tmp")
                    self._file_system_manager.create_directory(_safe_dir)
                    _log_path = str(Path(_safe_dir) / "history.log")
                _log_file = self._file_system_manager.open_file_for_append(_log_path)
                _tee = _Tee(_log_file)
                _tee.__enter__()
            except Exception:
                _tee = None

        try:
            # Erase the held wait region at the single point ahead of every
            # terminal write this turn: the plan header on success and the replan
            # notice on a parse or validation failure. rich erases a transient
            # line with a cursor-relative control, so a header or notice written
            # while the region still owns the current row fuses with the spinner;
            # closing the region once here keeps every later write on a clean
            # line. The region (opened during session planning) spans generation
            # -> erase; parse and validation emit nothing, so no silent tail.
            if is_session:
                self._user_interactor.end_waiting()

            # 1. Resolve Plan (Parse only)
            result = self._prepare_plan_parsing(
                plan, plan_content, plan_path, is_session
            )
            if isinstance(result, ExecutionReport):
                return result
            plan = result

            # 2. Context Preparation (Gather, Prune, Harvest)
            # We must harvest context BEFORE validation so that pruned paths persist across replans
            if is_session and plan_path and project_context is None:
                project_context = self._gather_fallback_context(plan_path)

            # Prune WHICHEVER context is present (primary or fallback) BEFORE
            # harvesting. prune() previously lived only in the fallback-only
            # re-gather helper, so the primary path (planning-gathered context)
            # was never pruned and resources.context grew unbounded.
            if (
                is_session
                and project_context is not None
                and self._pruning_service
                and not plan.is_communication_turn()
            ):
                status = plan.metadata.get("Status") if plan else None
                project_context = self._pruning_service.prune(
                    project_context, current_status=status
                )

            self._harvest_context(
                is_session=is_session,
                project_context=project_context,
                plan=plan,
            )

            # Resolve the persona that authored this turn so both the
            # interactive MESSAGE dispatch and the pipeline MESSAGE print
            # name it. The canonical session identity wins; the plan's
            # model-authored header is a stateless fallback.
            canonical_persona = _resolve_canonical_persona(project_context, plan)
            if canonical_persona:
                plan.metadata["Agent"] = canonical_persona

            # 3. Validation (passing refined context)
            result = self._validate_plan_with_context(
                plan,
                plan_path,
                is_session,
                project_context,
                allowed_actions=allowed_actions,
            )
            if isinstance(result, ExecutionReport):
                return result

            # Print the header bar (emoji + title) before execution logs (only
            # for session mode). The held wait region was already erased at the
            # top of this method, so the header lands on a clean line.
            if is_session:
                _print_header_bar(plan, is_session)

            # 4. Execution — the plan was validated above, so record that verdict
            # and skip the execution orchestrator's identical second pass.
            report = self._execution_orchestrator.execute(
                plan=plan,
                plan_content=plan_content,
                plan_path=plan_path,
                require_approval=require_approval,
                message=message,
                project_context=project_context,
                pipeline=pipeline,
                pre_validated=True,
            )

            # 4a. Empty user reply after communication turn → terminate session immediately (no report.md)
            if report and plan.is_communication_turn():
                user_reply = next(
                    (
                        log.details
                        for log in report.action_logs
                        if log.action_type == "MESSAGE"
                    ),
                    None,
                )
                if user_reply is not None and not user_reply.strip():
                    typer.secho(
                        format_termination_notice(
                            "Session terminated (empty message)."
                        ),
                        fg=typer.colors.YELLOW,
                        err=True,
                    )
                    return None  # type: ignore

            # 4. Turn Transition — handle the interrupt FIRST, then print user message
            # (Bug 40: _handle_interrupted_session captures the interrupt message from user;
            #  _print_user_message must run after to print it to terminal.)
            if (
                is_session
                and plan_path
                and self._is_pipeline_message_stop(pipeline, plan, report)
            ):
                # Pipeline MESSAGE turn: the agent is talking to the user, so
                # the turn stays un-finalized (no report.md, no next turn) and
                # is flagged awaiting_reply so `teddy resume` can inject the
                # user's reply. Terminal printing below still fires and the
                # report is returned unchanged so the CLI pipeline break fires.
                turn_dir = str(Path(plan_path).parent)
                turn_meta = self._session_service.load_turn_meta(turn_dir)
                turn_meta["awaiting_reply"] = True
                self._session_service.save_turn_meta(turn_dir, turn_meta)
            elif is_session and plan_path:
                # Keep the report reachable: the handler returns None to signal
                # termination, and a session that ends here still has to record
                # what ran, or a later resume would replay the whole plan.
                interrupted_report = report
                report = self._handle_interrupted_session(report, pipeline=pipeline)
                if report is None:
                    # A turn that ran nothing is not consumed: the reviewed plan
                    # is the whole record of the attempt, so resume re-presents
                    # it. The marker is still cleared, because a survivor
                    # outranks the pending plan and would finalize the turn.
                    # Never `finalize_turn` on either arm: transitioning would
                    # fabricate a next turn for a session that is ending.
                    if interrupted_report.has_executed_action:
                        self._lifecycle_manager.persist_report(
                            plan_path, interrupted_report
                        )
                    else:
                        self._lifecycle_manager.clear_execution_marker(plan_path)
                    typer.secho(
                        format_termination_notice("Session terminated."),
                        fg=typer.colors.YELLOW,
                        err=True,
                    )
                    return None  # type: ignore

                self._lifecycle_manager.finalize_turn(plan_path, report, plan=plan)

            # Print user message after all actions executed (only for session mode)
            # Uses plan.metadata["user_request"] which is populated by _dispatch_single_action
            # when the user provides a reply during execution.
            # Also extracts MESSAGE action replies from action_logs as a fallback
            # (see Bug 17: Bug 16's guard prevents MESSAGE replies from being stored
            # in plan.metadata["user_request"]).
            # Note: runs after _handle_interrupted_session so interrupt-captured messages are printed.
            if is_session:
                if pipeline and report:
                    # Pipeline mode: print agent's MESSAGE under correct header
                    # instead of "User Message:" (which is semantically incorrect
                    # in pipeline mode since no real user provided input).
                    for log in report.action_logs:
                        log_type = (getattr(log, "action_type", "") or "").upper()
                        if log_type == "MESSAGE":
                            content = (getattr(log, "details", "") or "").strip()
                            if content:
                                _print_agent_message(
                                    content, agent_name=canonical_persona
                                )
                            break
                else:
                    # Non-pipeline mode (interactive, YOLO): existing behavior unchanged
                    user_reply = plan.metadata.get("user_request", "") if plan else ""
                    action_logs = report.action_logs if report else []
                    _print_user_message(
                        user_reply, is_session, plan=plan, action_logs=action_logs
                    )

            return report

        finally:
            if _tee is not None:
                try:
                    _tee.__exit__(None, None, None)
                except Exception:
                    logger.exception("Failed to clean up Tee during session execute")

    def _is_pipeline_message_stop(
        self,
        pipeline: bool,
        plan: Optional[Plan],
        report: Optional[ExecutionReport],
    ) -> bool:
        """Detects a pipeline turn that must stop WITHOUT finalizing.

        A pipeline (-p) session turn whose report carries a non-empty MESSAGE
        action is the agent talking to the user: the turn must remain
        un-finalized (no report.md, no next turn) and be flagged
        `awaiting_reply` so `teddy resume` can inject the reply. Mirrors the
        detection idiom of the "4a. Empty user reply" termination block, so an
        EMPTY pipeline MESSAGE never reaches this guard (Bug 15 terminates
        first) and non-pipeline MESSAGE turns finalize normally.
        """
        if not pipeline or plan is None or not report:
            return False
        if not plan.is_communication_turn():
            return False
        user_reply = next(
            (log.details for log in report.action_logs if log.action_type == "MESSAGE"),
            None,
        )
        return user_reply is not None and bool(user_reply.strip())

    def _gather_fallback_context(self, plan_path: str) -> Any:
        """Gathers context for a session turn that arrived without one.

        Fallback-only path: NEVER hit when `project_context` is provided
        (the Wiring threads the planning-gathered context through the
        lifecycle funnel). This remains the single gather for turns that
        enter execute() without a context (PENDING_PLAN resume / replan
        path).
        """
        context_files = self._session_service.resolve_context_paths(plan_path)
        turn_dir = str(Path(plan_path).parent)
        turn_meta = self._session_service.load_turn_meta(turn_dir)
        # Identity is the turn's canonical ``meta.yaml`` record, the same source
        # the planner reads, never the plan's model-authored ``- **Agent:**``
        # header: a persona prompt may name itself twice (``assistant.md`` states
        # both ``Agent Name: Assistant`` and ``Role: General Assistant.``), so a
        # header-derived identity misses both the prompt and the persona overlay.
        agent_name = str(turn_meta.get("agent_name") or "Unknown")
        # Resolve the effective model exactly as the planner does: the turn's
        # explicit ``model_override``, then the persona entry, then ``llm.model``.
        # The carried ``model`` key is display data and never a resolution input.
        llm_overrides = resolve_agent_llm_overrides(
            self._config_service.get_setting("agents", {}), agent_name
        )
        model = resolve_effective_model(
            turn_meta.get("model_override"),
            llm_overrides.get("model"),
            self._config_service.get_setting("llm.model"),
        )

        total_window = self._llm_client.get_context_window(model=model)

        session_root = session_root_from_plan_path(plan_path)
        # Compute system prompt token count BEFORE context construction so the
        # ProjectContext DTO is born with correct data (no post-hoc patching needed).
        stored_mode = turn_meta.get("mode") if isinstance(turn_meta, dict) else None
        mode = resolve_action_mode(self._config_service, stored_mode=stored_mode)
        allowed_actions = allowed_actions_for(mode)
        system_prompt = self._prompt_manager.fetch_system_prompt(
            agent_name,
            Path(plan_path).parent,
            **(
                {"allowed_actions": allowed_actions}
                if allowed_actions is not None
                else {}
            ),
        )
        try:
            system_token_count = self._llm_client.get_text_token_count(
                system_prompt, model=model
            )
        except Exception:
            system_token_count = 0

        project_context = self._context_service.get_context(
            context_files=context_files,
            agent_name=agent_name,
            total_window=total_window,
            system_prompt_tokens=system_token_count,
            session_root=session_root,
            model=model,
            session_cost=resolve_session_cost(
                turn_meta, self._llm_client.supports_pricing(model=model)
            ),
        )

        if is_dataclass(project_context) and agent_name != getattr(
            project_context, "agent_name", None
        ):
            project_context = replace(
                cast(Any, project_context),
                agent_name=agent_name,
            )
        return project_context

    def _harvest_context(
        self,
        is_session: bool,
        project_context: Optional[Any],
        plan: Plan,
    ) -> None:
        """Harvests unselected context paths."""
        if is_session and project_context:
            if hasattr(project_context, "items") and project_context.items:
                pruned_paths = [
                    item.path for item in project_context.items if not item.selected
                ]
                if pruned_paths:
                    plan.metadata["pruned_context"] = encode_pruned_context(
                        pruned_paths
                    )
                else:
                    plan.metadata.pop("pruned_context", None)

    def _has_user_presence(self) -> bool:
        """Reports whether a human can answer a prompt right now.

        An absent environment port means presence is unknown rather than
        fabricated, so the interactive path is kept: production always wires
        one, and a hand-built orchestrator in a test decides for itself.
        """
        if self._system_environment is None:
            return True
        return bool(self._system_environment.isatty())

    def _handle_interrupted_session(
        self,
        report: ExecutionReport,
        pipeline: bool = False,
    ) -> Optional[ExecutionReport]:
        """Handles user interaction and metadata updates when a session is interrupted.

        The single prompt gates on User Presence, never on Plan Approval: a
        pipeline run or a run with no terminal attached has nobody to answer,
        so it declines silently and the caller records the turn as a declined
        quit. A reply is recorded once, in the report's metadata, which the
        assembler binds to the plan's own dict.
        """
        from teddy_executor.core.domain.models import ActionStatus, RunStatus
        from teddy_executor.core.utils.session_notices import format_interrupt_prompt

        if report.run_summary.status != RunStatus.INTERRUPTED:
            return report

        if any(log.status == ActionStatus.INTERRUPTED for log in report.action_logs):
            # A killed command leaves the session loop holding the guard, so the
            # loop owns the question; asking again here would prompt twice for a
            # single press.
            return report

        if pipeline or not self._has_user_presence():
            return None

        # A reviewer quit asked nothing of the operator yet, so the operator is
        # asked here, once, with the key they actually pressed.
        new_message = self._user_interactor.ask_question(
            format_interrupt_prompt(report.metadata.get("interrupt_source"))
        )

        # If still empty after potential prompt, return None to signal session termination.
        if not new_message:
            return None

        # The mapping is mutable even in a frozen dataclass, and the assembler
        # binds it to the plan's own dict, so this one write also feeds the
        # console echo that reads the plan's annotation.
        report.metadata["user_request"] = new_message
        # Rebuild the field so the reply shows in the report.md header.
        return replace(report, user_request=new_message)

    def _prepare_plan_parsing(
        self,
        plan: Optional[Plan],
        plan_content: Optional[str],
        plan_path: Optional[str],
        is_session: bool,
    ) -> Plan | ExecutionReport:
        """Handles parsing only, potentially triggering a replan on structural error."""
        if plan:
            plan.is_session = is_session

        # Defensive check for missing plan file
        if plan_path and not plan_content:
            if not self._file_system_manager.path_exists(plan_path):
                error_msg = f"Plan file not found: {plan_path}"
                if is_session:
                    return self._lifecycle_manager.trigger_replan(
                        plan_path=plan_path,
                        errors=[error_msg],
                        original_plan_content="",
                    )
                return self._replanner.build_failure_report(
                    errors=[error_msg],
                    title="Missing Plan",
                    rationale="The plan file could not be found on disk.",
                    failed_resources={},
                )

        content = plan_content or (
            self._file_system_manager.read_raw_file(plan_path) if plan_path else ""
        )
        if not plan:
            try:
                plan = self._plan_parser.parse(content, plan_path=plan_path)
            except Exception as e:
                if is_session and plan_path:
                    replan_kwargs: dict[str, Any] = {
                        "plan_path": plan_path,
                        "errors": [f"Structural error: {str(e)}"],
                        "original_plan_content": content,
                    }
                    extracted_title = _extract_plan_title(content)
                    if extracted_title:
                        replan_kwargs["title"] = extracted_title
                    return self._lifecycle_manager.trigger_replan(**replan_kwargs)
                raise
        return plan

    def _validate_plan_with_context(
        self,
        plan: Plan,
        plan_path: Optional[str],
        is_session: bool,
        project_context: Optional[Any],
        allowed_actions: Optional[frozenset[str]] = None,
    ) -> Plan | ExecutionReport:
        """Handles logical validation with optional refined context."""
        context_paths = None
        effective_allowed = allowed_actions
        if is_session and plan_path:
            turn_meta = self._session_service.load_turn_meta(
                str(Path(plan_path).parent)
            )
            stored_mode = turn_meta.get("mode") if isinstance(turn_meta, dict) else None
            mode = resolve_action_mode(self._config_service, stored_mode=stored_mode)
            effective_allowed = allowed_actions_for(mode)
            # Prefer active project context (respecting pruning) if available
            if project_context and hasattr(project_context, "items"):
                # Pruning logic already applied; group selected items by scope so
                # the split Session/History/Resources scopes reach the validator.
                context_paths = {
                    "Session": [],
                    "History": [],
                    "Resources": [],
                }
                for item in project_context.items:
                    if item.selected:
                        context_paths.setdefault(item.scope, []).append(item.path)
            else:
                context_paths = self._session_service.resolve_context_paths(plan_path)

        if effective_allowed is not None:
            errors = self._plan_validator.validate(
                plan, context_paths=context_paths, allowed_actions=effective_allowed
            )
        else:
            errors = self._plan_validator.validate(plan, context_paths=context_paths)
        if errors:
            content = (
                self._file_system_manager.read_raw_file(plan_path) if plan_path else ""
            )
            return self._handle_logical_validation_errors(
                plan, errors, content, plan_path, is_session
            )

        return plan

    def _is_session_mode(self, plan_path: Optional[str]) -> bool:
        """Determines if the orchestrator should operate in Session Mode."""
        if not plan_path:
            return False
        meta_path = Path(plan_path).parent / "meta.yaml"
        return self._file_system_manager.path_exists(str(meta_path))

    def _parse_and_handle_structural_errors(
        self, content: str, plan_path: Optional[str], is_session: bool
    ) -> Plan:
        """Parses the plan and triggers a replan on structural failure."""
        try:
            return self._plan_parser.parse(content, plan_path=plan_path)
        except Exception as e:
            if is_session and plan_path:
                # Ensure the rich diagnostic is visible to the user
                self._user_interactor.display_message(str(e))
                self._lifecycle_manager.trigger_replan(
                    plan_path=plan_path,
                    errors=[f"Structural error: {str(e)}"],
                    original_plan_content=content,
                )
                # Re-planning is already handled by trigger_replan
                raise RuntimeError(
                    "Structural validation failed. Re-plan triggered."
                ) from e
            raise

    def _handle_logical_validation_errors(  # noqa: PLR0913
        self,
        plan: Plan,
        errors: list[Any],
        content: str,
        plan_path: Optional[str],
        is_session: bool,
    ) -> ExecutionReport:
        """Formats logical errors and handles the failure report/replan."""
        rich_ast = (
            format_hybrid_ast_view(plan.source_doc, errors) if plan.source_doc else ""
        )
        error_messages = [e.message for e in errors]

        failed_resources = self._replanner.gather_failed_resources(
            errors, is_session=is_session
        )

        if is_session and plan_path:
            return self._lifecycle_manager.trigger_replan(
                plan_path=plan_path,
                errors=error_messages,
                original_plan_content=content,
                title=plan.title,
                rationale=plan.rationale,
                failed_resources=failed_resources,
                validation_ast=rich_ast,
                original_actions=plan.actions,
                plan=plan,
                is_session=is_session,
            )

        return self._replanner.build_failure_report(
            errors=error_messages,
            title=plan.title,
            rationale=plan.rationale,
            failed_resources=failed_resources,
            validation_ast=rich_ast,
            original_actions=plan.actions,
        )
