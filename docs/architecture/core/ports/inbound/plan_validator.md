# Component Design: IPlanValidator
- **Status:** Implemented
- **Classification:** Core Inbound Port
- **Source:** [`src/teddy_executor/core/ports/inbound/plan_validator.py`](/src/teddy_executor/core/ports/inbound/plan_validator.py)

## Purpose
Defines the inbound port for pre-flight validation of a `Plan` before execution. In session-aware mode it validates action targets against the current working context, and an optional allow-list carries the active action mode's allowed actions. The port is implemented by the `PlanValidator` service.

## Consumers
- [`ExecutionOrchestrator`](../../services/execution_orchestrator.md): Runs validation before executing an approved plan.
- [CLI Adapter](../../../adapters/inbound/cli.md): Drives validation in the manual `execute` flow.

## Dependencies
- **`Plan`** (`teddy_executor.core.domain.models.plan`): The validated object.

## Class Invariants
- `side_effect_free`: Validation must not modify the filesystem.

## Inbound Ports
- **`IPlanValidator`**: Exposes the single `validate(...)` operation.

## Outbound Ports
None — the port declares no injected dependencies.

## Data Contracts
- **`ValidationError`** (DTO): `action_index: int` and `message: str`; a mode rejection's message names the action and the allowed set.

## Operations

### `validate(plan, context_paths=None, allowed_actions=None) -> list[ValidationError]`
- **Preconditions:** `plan` is a valid `Plan`; `allowed_actions` is optional, and omitting it permits all seven actionable actions.
- **Postconditions:** Returns the accumulated `ValidationError` list; an empty list means the plan passed. A non-`MESSAGE` action outside a supplied allow-list yields one error naming the action and the allowed set, and `MESSAGE` remains exempt.
- **Exceptions:** None — failures are returned, not raised.
