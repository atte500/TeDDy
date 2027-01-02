# Component Design: SessionLifecycleManager
- **Status:** Implemented
- **Classification:** Core Service
- **Source:** [`src/teddy_executor/core/services/session_lifecycle_manager.py`](/src/teddy_executor/core/services/session_lifecycle_manager.py)

## Purpose
Owns the lifecycle of a session's turns: the resume state machine, automated re-plan coordination, report persistence, and the transition into the next turn. It is the one writer of a turn's `report.md`, which makes it the component every resume and interrupt path depends on for a complete audit trail.

## Consumers
- [`SessionOrchestrator`](./session_orchestrator.md): Delegates `resume`, `trigger_replan`, `persist_report`, and `finalize_turn` to this service, so the orchestrator holds the turn loop while this service owns the turn boundary.
- Composition root (`src/teddy_executor/container.py`): The only construction site, resolving the service with its `SessionPorts` bundle.
- `SessionPlanner`: Receives the `trigger_new_plan` call issued while this service coordinates a replan.

## Dependencies
Injected as one `SessionPorts` bundle (`core/domain/models/planning_ports.py`), so a test substitutes one value object rather than a collaborator list:
- [`ISessionManager`](../ports/outbound/session_manager.md): Reads the session state and turn metadata, and performs `transition_to_next_turn`.
- [`IFileSystemManager`](../ports/outbound/file_system_manager.md): Writes `report.md` and removes the in-flight marker.
- [`IMarkdownReportFormatter`](../ports/outbound/markdown_report_formatter.md): Renders the report body.
- [`IUserInteractor`](../ports/outbound/user_interactor.md): Asks the presence-gated resume prompts.
- [`SessionPlanner`](./session_planner.md): Starts a turn's planning phase.
- [`SessionReplanner`](./session_replanner.md): Builds the validation-failure report and triggers the replan turn.
- [`IPlanParser`](../ports/inbound/plan_parser.md): Parses a pending or awaiting plan (optional).
- `ITimeService`: Injected clock (optional).
- [`IExecutionReportAssembler`](../ports/outbound/execution_report_assembler.md): Assembles a synthesized report (optional).
- [`ISystemEnvironment`](../ports/outbound/system_environment.md): Gates the resume prompts on terminal presence (optional).

## Class Invariants
- `persistence_precedes_transition`: `finalize_turn` calls `persist_report` before `transition_to_next_turn`, so a turn is never transitioned into the next one without its report on disk.
- `marker_cleared_after_report`: `persist_report` writes `report.md` and only then delegates to `clear_execution_marker`, so the marker never outlives the report that supersedes it. A turn finalized without ever being marked skips the removal, because the primitive is absent-tolerant.
- `marker_clear_is_idempotent`: `clear_execution_marker` removes `EXECUTION_STARTED_MARKER` when present and writes nothing when absent, so it is safe on a plan rejected by pre-flight validation, on a reviewer quit before dispatch, and on a second call. It is public rather than internal because the orchestrator's declined-quit arm calls it on a turn that records no report: a surviving marker outranks the pending plan and would send resume into hard-kill recovery, finalizing exactly the turn the quit gate left open.
- `tee_single_install`: `tee_active` records whether the history-log tee is installed, so planning output is captured exactly once per session.
- `presence_gates_prompts`: Every resume prompt is gated on `isatty()` plus the `pipeline` flag, never on plan approval.
- `held_wait_never_leaks`: The transient wait opened during planning may be held open so the orchestrator erases it once the plan is visible. Two non-success arms still close it — the planner erases its own region before returning `CANCELLED`, and this turn handler's `except BaseException` calls `end_waiting()` and re-raises — so a failure between planning and the orchestrator's post-header erase cannot leave the transient line on screen. The erase is unbalanced-safe, so a failure that arrives after the region already closed re-erasing is harmless.
- `empty_response_replans`: When `trigger_new_plan` raises `EmptyModelResponseError`, the turn handler calls `end_waiting()` and routes through `trigger_replan` with `title="Empty Model Response"` and `is_session=True`, so the empty completion is recorded as a validation-failure turn carrying the canonical hint and the replan turn is planned.

## Inbound Ports
None — concrete service with no inbound port. [`SessionOrchestrator`](./session_orchestrator.md) is the mixin-free caller, and its own port (`IRunPlanUseCase`) is what the CLI depends on.

## Outbound Ports
- **`SessionPorts`**: The bundle listed under Dependencies; `plan_parser`, `time_service`, `report_assembler`, and `system_environment` are optional, and the dataclass ships no concrete defaults.

## Data Contracts
- **`SessionState`** (`Enum` with string values, [`session_manager`](../ports/outbound/session_manager.md)): The resume state machine's input; this service branches on `EMPTY`, `PENDING_PLAN`, and `COMPLETE_TURN`.
- **`EXECUTION_STARTED_MARKER`** (str constant, [`session_manager`](../ports/outbound/session_manager.md)): The turn-scoped in-flight filename that tells a mid-execution kill from a never-dispatched turn.
- **`InvalidPlanError`** (from `core/ports/inbound/plan_parser.py`, inheriting `TeddyError`): A structurally invalid pending plan, propagated to the CLI boundary.
- **`EmptyModelResponseError`** (from `core/domain/models/exceptions.py`, inheriting `TeddyError`): An empty or whitespace-only completion caught in the turn handler and routed through `trigger_replan` as a validation failure titled `Empty Model Response`.

## Operations

### `resume(session_name, orchestrator, require_approval=True, project_context=None, pipeline=False, message=None) -> tuple[str, Optional[ExecutionReport]]`
- **Preconditions:** `session_name` identifies an existing session directory. `orchestrator` is the run-plan use case this resume will drive.
- **Postconditions:** Runs the session state machine and returns `(actual_session_name, report)`. The name may differ from the argument when planning renames the session; a session stays in one folder for its lifetime. `report` is `None` when the resume terminates without running a turn. A present-but-blank `message` asks the human for the next instruction when one is reachable, while an awaiting-reply turn keeps its own prompt. A pipeline `resume` with no reply re-prints the awaiting turn's agent MESSAGE framed with the turn's canonical persona (read from `meta.yaml`) and leaves the turn flagged awaiting.
- **Exceptions:**
  - `InvalidPlanError`: The pending plan cannot be parsed; the boundary renders the failure and the turn is finalized as a validation failure.

### `trigger_replan(plan_path, errors, original_plan_content, title="Unknown Plan", rationale="Structural Error", failed_resources=None, is_session=False, validation_ast=None, original_actions=None, plan=None) -> ExecutionReport`
- **Preconditions:** `errors` is a non-empty list of validation findings; `plan_path` names the turn whose plan failed.
- **Postconditions:** Announces the replan, builds the validation-failure report, finalizes the turn as a validation failure, triggers the replan turn, and returns the report.

### `persist_report(plan_path, report) -> None`
- **Preconditions:** `plan_path` names the turn directory receiving the report. Whether a turn records a report at all is the caller's decision: `finalize_turn` always persists, while the interrupt path persists only when `ExecutionReport.has_executed_action` holds, so a declined quit that ran nothing keeps its plan and gains no report.
- **Postconditions:** Formats the report, writes `<turn>/report.md` at a root-relative path, then delegates the marker removal to `clear_execution_marker`. The persistence half of `finalize_turn`, exposed on its own because an interrupt that ends a session must record what ran without creating a successor turn.

### `clear_execution_marker(plan_path) -> None`
- **Preconditions:** `plan_path` names the turn whose in-flight marker should be dropped; the marker itself may be absent.
- **Postconditions:** Removes `<turn>/execution.started` when it exists and returns without writing anything when it does not, so a caller never tests for the marker first. Idempotent, because a second call finds nothing to remove.

### `finalize_turn(plan_path, report, is_validation_failure=False, plan=None) -> str`
- **Preconditions:** `plan_path` names the turn being finalized.
- **Postconditions:** Persists the report, reads the turn's recorded cost, extracts the manual pruning paths from `plan.metadata`, and returns the next turn directory produced by `transition_to_next_turn`.
- **Exceptions:**
  - `TeddyError`: Propagated from the session manager when the transition cannot write its turn metadata.
