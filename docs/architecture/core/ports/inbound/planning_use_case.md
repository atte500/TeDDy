# Component Design: IPlanningUseCase
- **Status:** Implemented
- **Classification:** Core Inbound Port
- **Source:** [`src/teddy_executor/core/ports/inbound/planning_use_case.py`](/src/teddy_executor/core/ports/inbound/planning_use_case.py)

## Purpose
Declares the contract for generating an AI plan for a turn from the assembled context and the user's instruction. A generation reports the turn's cost and the context it gathered, so one gather per turn feeds both presentation and execution.

## Consumers
- [`SessionPlanner`](../../services/session_planner.md): Calls `generate_plan` to start a turn's planning phase, requesting the held wait region it erases once the plan is visible.
- [`SessionReplanner`](../../services/session_replanner.md): Calls `generate_plan` to plan the corrected turn after a validation failure, without the hold.
- [Composition Root](/src/teddy_executor/container.py): Binds the port to `PlanningService`.

## Dependencies
None — a port declares a contract; implementations supply their own collaborators.

## Class Invariants
None — stateless abstract interface.

## Inbound Ports
- **`IPlanningUseCase`**: Exposes `generate_plan(...)`; the contract every planning implementation satisfies.

## Outbound Ports
None declared by the port itself.

## Data Contracts
- **`ProjectContext`** (`teddy_executor.core.domain.models`): The gathered context returned to the caller, so a single gather per turn feeds both presentation and execution.
- **`hold_wait`** (keyword-only `bool`, default `False`): Whether a successful generation leaves the transient wait region open for the caller to erase once the plan is visible; a failure or interrupt still erases it, and the default erases at completion.

## Operations

### `generate_plan(user_message, turn_dir, context_files=None, *, hold_wait=False) -> tuple[str, float, ProjectContext]`
- **Preconditions:** `turn_dir` names the directory receiving the turn's artifacts.
- **Postconditions:** Writes `input.md` and `plan.md` for the turn and returns `(plan_path, turn_cost, project_context)`. With `context_files` omitted, the implementation resolves the session and turn manifests from `turn_dir`. An empty or whitespace-only completion is not retried: its billed cost and empty `plan.md` persist before `EmptyModelResponseError` is raised. A raised failure or interrupt still erases the transient wait; with `hold_wait` set, a successful generation leaves the region open for the caller to erase once the plan is visible.
- **Exceptions:**
  - `ConfigurationError`: The active configuration fails the preflight check, or the request exceeds the model's context window.
  - `EmptyModelResponseError`: The completion returned empty or whitespace-only content; raised after the attempt's cost and empty `plan.md` persist, so the caller records a billed validation-failure turn.
