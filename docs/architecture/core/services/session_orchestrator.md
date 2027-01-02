# Component Design: SessionOrchestrator
- **Status:** Implemented
- **Classification:** Core Service
- **Source:** [`src/teddy_executor/core/services/session_orchestrator.py`](/src/teddy_executor/core/services/session_orchestrator.py)

## Purpose
Implements the `IRunPlanUseCase` inbound port as a decorator-style service that wraps the stateless `ExecutionOrchestrator` to add stateful session behavior. It parses and validates the turn plan, gathers and prunes context, persists the formatted report, drives turn transitions, and renders turn visibility to the terminal.

## Consumers
- [SessionLifecycleManager](/src/teddy_executor/core/services/session_lifecycle_manager.py): Drives `execute` and `resume` for every session turn.
- [CLI Adapter](../../adapters/inbound/cli.md): Starts and resumes sessions through the lifecycle funnel.
- [Composition Root](/src/teddy_executor/container.py): Constructs the orchestrator and injects its collaborators.

## Dependencies
- [`ExecutionOrchestrator`](./execution_orchestrator.md): The wrapped stateless executor that runs the plan.
- [`ISessionManager`](../ports/outbound/session_manager.md): Loads and saves turn metadata during transitions.
- [`IFileSystemManager`](../ports/outbound/file_system_manager.md): Reads the plan file and persists the report.
- [`IPlanValidator`](../ports/inbound/plan_validator.md): Runs pre-flight validation, then records the passing verdict so the wrapped executor skips its identical second pass.
- [`IPlanParser`](../ports/inbound/plan_parser.md): Parses raw plan content.
- [`IUserInteractor`](../ports/outbound/user_interactor.md): Prompts the user when a plan is interrupted.
- [SessionLifecycleManager](/src/teddy_executor/core/services/session_lifecycle_manager.py): Owns the resume funnel, the tee guard, finalization, and replan triggers.
- [`SessionReplanner`](./session_replanner.md): Builds failure reports for non-session runs.
- [`ContextService`](./context_service.md): Gathers context when the turn arrives without one.
- [`IConfigService`](../ports/outbound/config_service.md): Supplies the `agents` block and the configured model for the fallback context path.
- [`ILlmClient`](../ports/outbound/llm_client.md): Reports the context window and token counts.
- [`PromptManager`](./prompt_manager.md): Resolves the system prompt for token counting.
- [`SessionPruningService`](./session_pruning_service.md): Optional. Prunes context items before harvesting.
- **`ISystemEnvironment`** (port): Optional, resolved by the composition root. Reports whether a terminal is attached, so the interrupt prompt gates on User Presence rather than on Plan Approval. An absent port means presence is unknown, never absent.

## Class Invariants
- `tee_single_install`: The orchestrator installs the history-log tee only when `SessionLifecycleManager.tee_active` is `False`, so planning output is captured once.
- `mandatory_prune`: `prune()` runs on every session turn that is not a communication turn, on whichever context is present, and strictly before `_harvest_context`, because a message turn never shows the reviewer and the user cannot prevent pruning they never see.
- `single_gather_per_turn`: A provided `project_context` is forwarded as-is; the in-execute re-gather runs only when `project_context is None`. That fallback gather passes its session-directory cache path as `session_root`, so the partition gates on the session being rendered.
- `harvest_before_validation`: Pruned paths are recorded before validation so they persist across a replan.
- `history_log_never_at_root`: The tee path is redirected under `.tmp/` when it would resolve to the project root.
- `interrupt_prompt_ownership`: The boundary asks how to proceed only when no command was killed. The discriminator is the presence of an `ActionStatus.INTERRUPTED` log: the assembler derives it from a child the shell adapter actually terminated, and a killed command already leaves the session loop holding the guard, which asks for that same press. A reviewer quit leaves no such log, so this boundary asks, naming the key from `report.metadata["interrupt_source"]` through `format_interrupt_prompt`.
- `interrupt_presence_gate`: The single prompt gates on User Presence — `pipeline` or the injected `ISystemEnvironment.isatty()` — never on Plan Approval, because the two signals are independent: a yolo run at a terminal has presence and no approval, a pipeline run has neither. Without presence the handler asks nothing and returns `None` with no output of its own, which resolves through the same decline arm an empty answer reaches instead of blocking on a question nobody can answer. The interrupt notice an operator sees on that path is printed by the adapter boundary's `handle_interrupt`, and the decline arm prints the termination notice, so the handler owns neither text. An absent port means presence is unknown, never absent, so a hand-built orchestrator keeps the interactive path.
- `interrupt_persistence_gate`: An interrupt that ends the session records the turn on one predicate, `ExecutionReport.has_executed_action`. A reply needs no predicate, because the handler returns the updated report and `finalize_turn` records it. A declined quit with an executed action persists `report.md` through `SessionLifecycleManager.persist_report`; a declined quit that ran nothing calls `SessionLifecycleManager.clear_execution_marker` instead, leaving the reviewed plan as the turn's record so `resume` re-presents it. Neither arm calls `finalize_turn`, which would also transition and fabricate a next turn for a session that is ending.
- `interrupt_marker_clear_unconditional`: The marker clear runs on both interrupted arms, because a surviving `execution.started` outranks a pending plan: `resume` would route into hard-kill recovery and finalize exactly the turn the gate left open. An unattended drain has already written the marker, so the unconditional clear is what keeps its gated turn pending.
- `reply_recorded_once`: The reply is written once, into `report.metadata["user_request"]`, which the assembler binds to the plan's own dict. One write therefore feeds both the rendered `## User Request` section and the console echo, so a second write to the plan is redundant rather than load-bearing.
- `fallback_model_precedence`: `_gather_fallback_context` resolves the effective model exactly as the planner does (`model_override`, then the persona entry, then `llm.model`) and threads it into the context window, the system-prompt token count, and the context gathering. The carried `model` key is display data only.
- `pre_validated_delegation`: `execute` validates the plan once and then delegates to the wrapped executor with `pre_validated=True`, so the identical second pass is skipped and a clean plan passes a single time; a genuinely failing plan is rejected by this pass and never reaches the executor.
- `canonical_persona_source`: `execute` resolves the turn's persona from the canonical `project_context.agent_name` (canonicalized, rejecting a blank, `Unknown`, or non-string identity), falls back to the plan's model-authored `- **Agent:**` header verbatim for a stateless run, and overrides `plan.metadata["Agent"]` before dispatch. The interactive dispatcher reads that key and the pipeline MESSAGE print is handed the same name, so both surfaces name the persona that authored the turn.
- `wait_erased_after_header`: In session mode the held planning wait region is erased immediately after `_print_header_bar`, so the plan is visible the instant the transient line clears and the region is never leaked on the success path.
- `stored_mode_validation`: `_validate_plan_with_context` resolves the session's stored action mode from the turn's `meta.yaml` whenever the plan carries a session path and forwards `allowed_actions` to `IPlanValidator.validate` only when the mode is restricted, so unrestricted turns keep the original call shape. `_gather_fallback_context` resolves the same mode and threads the allow-list into `fetch_system_prompt`.

## Inbound Ports
- **`IRunPlanUseCase`**: Exposes `execute(...)` and `resume(...)`.

## Outbound Ports
- **`ISessionManager`**, **`IFileSystemManager`**, **`IPlanValidator`**, **`IPlanParser`**, **`IUserInteractor`**, **`IConfigService`**, **`ILlmClient`**: Consumed through their contracts; see Dependencies.

## Data Contracts
- **`ExecutionReport`** (`teddy_executor.core.domain.models.execution_report`): Produced and returned by every run.
- **`Plan`** (`teddy_executor.core.domain.models.plan`): The parsed turn plan; its `metadata` carries `Status`, `Agent`, `user_request`, and `pruned_context`.
- **`ExecutionReport.metadata["interrupt_source"]`** (str, optional): The key the operator pressed, read by `_handle_interrupted_session` to name it in the interrupt prompt. Absent when nothing recorded a press.
- **`ExecutionReport.metadata`** (dict[str, str]): The plan's own mapping rather than a copy, because `ExecutionReportAssembler.assemble` binds it. The interrupt handler's single reply write therefore reaches both the rendered `## User Request` section, through the rebuilt `user_request` field, and the console echo, through `plan.metadata["user_request"]`.
- **`ProjectContext`** (`teddy_executor.core.domain.models.project_context`): Gathered, pruned, and harvested.

## Operations

### `execute(plan=None, plan_content=None, plan_path=None, require_approval=True, message=None, project_context=None, pipeline=False) -> ExecutionReport`
- **Preconditions:** At most one of `plan`, `plan_content`, or `plan_path` supplies the plan; an empty `message` signals termination.
- **Postconditions:** Returns the `ExecutionReport` for the turn. It validates the plan once and delegates to the wrapped executor with `pre_validated=True`, so the identical second validation pass is skipped; in session mode it erases the held planning wait region right after printing the header, harvests pruned context, persists `report.md`, and finalizes the turn. A pipeline turn ending with a non-empty MESSAGE sets `awaiting_reply` and skips finalization. An empty communication reply returns `None` and prints a termination notice. A declined interrupt resolves on `ExecutionReport.has_executed_action`: an action that ran with an outcome persists `report.md` before returning `None`, while a quit that executed nothing clears the in-flight marker and leaves the turn pending, so `resume` re-presents the reviewed plan instead of consuming the turn with an empty report.
- **Exceptions:** Propagates a parse error when not in session mode; a session-mode parse error triggers a replan instead.

### `resume(session_name, require_approval=True, project_context=None, pipeline=False, message=None)`
- **Preconditions:** `session_name` identifies an existing session.
- **Postconditions:** Delegates to `SessionLifecycleManager.resume`, which runs the session state machine. The lifecycle manager owns the presence-gated resume prompts: a blank `-m` on a READY/COMPLETE turn and on a non-awaiting `PENDING_PLAN` turn resolves through `_resolve_blank_message`, and `pipeline` is forwarded through the COMPLETE_TURN delegation so pipeline resumes never prompt.

### Module helpers
The module single-sources terminal rendering for session turns. `_print_initial_request` prints the initial user request and falls back to `initial_request.md`. `_print_header_bar` prints the plan status emoji and title. `_print_user_message` prints the user reply resolved from the direct message, `plan.metadata["user_request"]`, or the MESSAGE action log. `_print_agent_message` prints the agent MESSAGE under the shared cyan `--- MESSAGE from <Persona> ---` framing followed by a blank line, shared with the `resume -p` stop-again path; it canonicalizes a supplied `agent_name` for display and falls back to the product name `TeDDy` when none is supplied or the name is blank. On a terminal it renders the body through `render_message_body` (`core/utils/message_renderer.py`), which formats prose through `Markdown` at an unbounded width and re-emits it so the terminal owns the fold and a resize reflows the visible body, re-emits each fenced block with its own dim verbatim delimiters on `background_color="default"`, and drops the inline-code fill through `inline_code_theme()`; otherwise it emits the raw Markdown with `typer.secho`, so pipeline and redirected output stay byte-identical. An optional injected `Console` is a test seam only, because the CLI runs under a non-TTY capture.
