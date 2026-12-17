# Component Design: SessionReplanner
- **Status:** Implemented
- **Classification:** Core Service
- **Source:** [`src/teddy_executor/core/services/session_replanner.py`](/src/teddy_executor/core/services/session_replanner.py)

## Purpose
Builds the validation-failure report that records a failed plan, gathers the contents of files named by validation errors when they are needed for feedback, and requests the corrected plan in the next turn.

## Consumers
- [`SessionLifecycleManager`](./session_lifecycle_manager.md): Calls `build_failure_report` and `trigger_replan_turn` in the replan seam to record a validation failure and plan past it.
- [`SessionOrchestrator`](./session_orchestrator.md): Calls `gather_failed_resources` and `build_failure_report` when a plan fails validation.
- [`SessionPorts`](/src/teddy_executor/core/domain/models/planning_ports.py): Declares `replanner: SessionReplanner` in the session ports bundle.
- [Composition Root](/src/teddy_executor/container.py): Constructs the replanner and injects it through the session ports bundle.

## Dependencies
- [`IFileSystemManager`](../ports/outbound/file_system_manager.md): Checks for and reads the contents of failed-resource files for non-session feedback.
- [`PlanningService`](./planning_service.md): Generates the corrected plan for the next turn through `generate_plan`.

## Class Invariants
- `validation_failed_report_shape`: `build_failure_report` returns an `ExecutionReport` with `RunStatus.VALIDATION_FAILED`, one shared `now` timestamp for `start_time` and `end_time`, an empty `action_logs` list, and the caller's title, rationale, errors, and session flag.
- `session_skips_resource_io`: `gather_failed_resources` returns `{}` without any file-system access when `is_session` is `True`, because the failed resources already ride in `input.md`.
- `best_effort_resource_gather`: A failed-resource path that is missing or unreadable is skipped rather than aborting the replan, so the failure report is still built.
- `nested_empty_tolerated`: `trigger_replan_turn` catches `EmptyModelResponseError` and logs it at WARNING without a traceback, leaving the next turn's empty `plan.md` on disk for the CLI turn loop to retry under `SessionLoopGuard`.

## Inbound Ports
None — concrete service consumed through the `SessionPorts` bundle, not exposed as an inbound port.

## Outbound Ports
- **`IFileSystemManager`**: Reads the contents of failed-resource files for feedback.
- **`PlanningService`**: The planning use case consumed by `trigger_replan_turn`.

## Data Contracts
- **`ExecutionReport`** (`teddy_executor.core.domain.models.execution_report.ExecutionReport`): The validation-failure report built by `build_failure_report`, carrying the title, rationale, validation result, and session flag.
- **`RunStatus`** and **`RunSummary`** (`teddy_executor.core.domain.models.execution_report`): The `VALIDATION_FAILED` status and the `"Plan validation failed."` summary error the report carries.
- **`EmptyModelResponseError`** (`teddy_executor.core.domain.models.exceptions.EmptyModelResponseError`, inheriting `TeddyError`): The empty-completion error that `trigger_replan_turn` catches and tolerates.

## Operations

### `build_failure_report(errors, title, rationale, failed_resources, validation_ast=None, original_actions=None, is_session=False) -> ExecutionReport`
- **Preconditions:** `errors` is the list of validation findings for the failed plan.
- **Postconditions:** Returns an `ExecutionReport` with `RunStatus.VALIDATION_FAILED`, the supplied title, rationale, failed resources, optional validation AST and original actions, and the session flag; `start_time` and `end_time` are the same `datetime.now(timezone.utc)` value.
- **Exceptions:** None raised by this method.

### `trigger_replan_turn(next_turn_dir) -> None`
- **Preconditions:** `next_turn_dir` is the directory of the turn that receives the corrected plan.
- **Postconditions:** Calls `PlanningService.generate_plan(user_message=None, turn_dir=next_turn_dir)` to plan the next turn.
- **Exceptions:**
  - `EmptyModelResponseError`: Caught and logged at WARNING; the next turn keeps its empty `plan.md` and the session loop retries planning. Other planning errors propagate.

### `gather_failed_resources(errors, is_session=False) -> dict[str, str]`
- **Preconditions:** `errors` is the list of validation findings; each finding may carry a `file_path` attribute.
- **Postconditions:** Returns a mapping from each error's `file_path` to its file content. Returns an empty mapping without I/O when `is_session` is `True`, and skips any path that is missing or unreadable.
- **Exceptions:** None — unreadable resources are skipped best-effort.
