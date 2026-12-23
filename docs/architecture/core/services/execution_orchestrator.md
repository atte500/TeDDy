# Component Design: ExecutionOrchestrator
- **Status:** Implemented
- **Classification:** Core Service
- **Source:** [`src/teddy_executor/core/services/execution_orchestrator.py`](/src/teddy_executor/core/services/execution_orchestrator.py)

## Purpose
Implements the `IRunPlanUseCase` inbound port. It runs a parsed `Plan` atomically by validating it, optionally reviewing it, dispatching each action, and assembling the final `ExecutionReport`, with no knowledge of session history.

## Consumers
- [CLI Adapter](../../adapters/inbound/cli.md): Drives the `execute` flow and session resumption through the `IRunPlanUseCase` port.
- [`SessionOrchestrator`](./session_orchestrator.md): Wraps this orchestrator for session-aware turns.
- [Composition Root](/src/teddy_executor/container.py): Registers `ExecutionOrchestrator` and binds it to `IRunPlanUseCase`.

## Dependencies
- [`IPlanParser`](../ports/inbound/plan_parser.md): Parses raw plan content into a `Plan`.
- [`IPlanValidator`](../ports/inbound/plan_validator.md): Runs pre-flight validation, skipped when the caller records a passing verdict via `pre_validated`.
- [`ActionExecutor`](/src/teddy_executor/core/services/action_executor.py): Confirms and dispatches each action, receiving the plan-level facts this orchestrator forwards. It holds no component design doc, so its role in that pass-through is documented here and in the dispatcher's contract.
- [`IFileSystemManager`](../ports/outbound/file_system_manager.md): Reads plan files and writes temporary plans.
- [`IExecutionReportAssembler`](../ports/outbound/execution_report_assembler.md): Builds the final report.
- [`IUserInteractor`](../ports/outbound/user_interactor.md): Displays messages.
- [`IPlanReviewer`](../ports/inbound/plan_reviewer.md): Optional batch plan review.
- [`InterruptGuard`](/src/teddy_executor/core/utils/interrupt_guard.py): Optional two-phase Ctrl+C drain.

## Class Invariants
- `stateless_execution`: The service holds no session history and no knowledge of future turns.
- `ports_via_dto`: Every collaborator arrives through the `OrchestratorPorts` DTO; the service holds no container reference.
- `halt_on_failure`: A `FAILURE` action without `allow_failure` halts the remaining actions; the flag is honored uniformly on EXECUTE, READ, MOVE, and DELETE, and the skip hint naming those four verbs is emitted when a halt occurs.
- `communication_turn_bypass`: A communication turn bypasses the reviewer and step-by-step confirmation.
- `interrupt_drain`: When the interrupt guard is set, every remaining action is skipped with the interrupt reason and the loop exits normally.
- `single_validation_pass`: A port-mediated run validates the plan exactly once. `SessionOrchestrator` validates, prints the header, then delegates with `pre_validated=True`, so `execute` skips its own identical pass and its `InvalidPlanError` never fires on an already-passed plan. The flag defaults to `False`, so a direct or stateless caller still validates and raises. Both call shapes return byte-identical verdicts, so the skip cannot change an outcome: a clean plan passes once, and a genuinely failing plan is still rejected by the orchestrator's own pass.

- `execution_order_is_recorded`: Every action the loop resolves records an `execution_sequence` at the single append site, and the assembled log list is returned ordered by that stamp, so the console and the report describe the order actions actually ran rather than the order they sit in the plan. `_stamp_action` assigns `plan.next_execution_sequence()` only when the field is `None`, because a hand-executed action was already numbered by the reviewer and re-stamping it would collapse the interleaving between it and the batch that followed. `_order_logs_by_sequence` is a stable sort, so equally numbered entries keep their append order. `_emit_preexecuted_console_prelude` announces reused actions before the loop dispatches, so the console's first lines belong to work that happened before the batch. `_handle_interrupted_execution` builds its logs outside the loop and never calls the ordering helper, so an interrupted report keeps document order by construction.
- `session_marker`: A session turn writes an empty `execution.started` marker into its turn directory after validation and review succeed and immediately before the first dispatch; a stateless run and an interrupted review write none. The marker outlives dispatch only until the turn is finalized, which clears it once the report exists.
- `interrupt_source_is_consumed_once`: An interrupted execution stamps the pressed key onto `report.metadata["interrupt_source"]` before the report is assembled and clears it from the `InterruptGuard` in the same step. The guard is process-global and `interrupt_scope` clears its source only on entry, so an unconsumed press would label a later interrupt with the key that caused an earlier one. The stamp lands on the plan's metadata, which is the same mutable dict the assembler hands to the report, so no second write is needed.
- `temp_plan_cleanup`: A generated temporary plan file is removed in a `finally` block.
- `session_scope_passthrough`: At dispatch time the session root is derived once from the plan's own path (`session_root_from_plan_path` in `core.utils.paths`) and forwarded with `agent_name` and `is_session` into `ActionExecutor.confirm_and_dispatch`, so a READ on a URL is built with the session's cache scope. A plan without an on-disk path has no session scope, and its actions run uncached rather than failing.
- `mode_allow_list_passthrough`: `execute` accepts an optional `allowed_actions` allow-list and forwards it to `IPlanValidator.validate`, so a stateless `--plan-content` run under `--mode` rejects disallowed actions before dispatch. Omitting it preserves the unrestricted `execute` behavior.

## Inbound Ports
- **`IRunPlanUseCase`**: Exposes `execute(...)`; `resume(...)` raises `NotImplementedError` because sessions are not supported here.

## Outbound Ports
None declared directly — the service consumes the concrete services and ports bundled in `OrchestratorPorts`, listed under Dependencies.

## Data Contracts
- **`OrchestratorPorts`** (`teddy_executor.core.domain.models.orchestrator_ports`): The injected DTO bundling the parser, validator, action executor, file system, report assembler, user interactor, optional reviewer, and optional interrupt guard.
- **`ActionData.execution_sequence`** (`teddy_executor.core.domain.models.plan`): The stamp both surfaces are ordered by, `None` until its action is resolved; see `Plan` for the rule that assigns it.
- **`Plan`** and **`ExecutionReport`** (`teddy_executor.core.domain.models`): The executed object and its result.
- **`ReportAssemblyData`** (`teddy_executor.core.domain.models.report_assembly_data`): The input DTO for report assembly.
- **`ExecutionReport.metadata["interrupt_source"]`** (str, optional): The key the operator pressed to interrupt, present only on an interrupted run and only when an interrupt guard was injected. The session boundary reads it to name the key in its prompt instead of defaulting to Ctrl+C.
- **`InvalidPlanError`** (`teddy_executor.core.ports.inbound.plan_parser`): Raised when pre-flight plan validation fails.

## Operations

### `execute(plan=None, plan_content=None, plan_path=None, require_approval=True, message=None, project_context=None, pipeline=False, *, pre_validated=False, allowed_actions=None) -> ExecutionReport`
- **Preconditions:** Exactly one of `plan`, `plan_content`, or `plan_path` supplies the plan.
- **Postconditions:** Returns the assembled `ExecutionReport`. The method resolves the plan, validates it (unless the caller recorded a passing verdict via `pre_validated`, in which case the pass is skipped), performs the batch plan review, then — for a session plan — writes an empty `execution.started` marker into the turn directory immediately before the first dispatch, dispatches the actions, and assembles the report. Every dispatch carries the session root derived from the plan's path, so an action that reads a remote resource reaches it through the session cache. A user interrupt returns an `INTERRUPTED` report and writes no marker, and a plan that fails pre-flight validation (including a non-`MESSAGE` action outside a supplied `allowed_actions` allow-list) raises before any marker write. The report's action logs are ordered by each action's `execution_sequence`, so a plan whose middle action was run by hand and then submitted reports that action first.
- **Exceptions:**
  - `InvalidPlanError`: Plan pre-flight validation fails.
  - `ValueError`: No plan source (`plan`, `plan_content`, or `plan_path`) provided.

### `resume(session_name, require_approval=True, project_context=None) -> tuple[str, Optional[ExecutionReport]]`
- **Preconditions:** None.
- **Postconditions:** None — session resumption is not supported by this service.
- **Exceptions:**
  - `NotImplementedError`: Session resumption is unsupported by this service.
