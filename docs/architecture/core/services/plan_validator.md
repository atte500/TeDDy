# Component Design: PlanValidator
- **Status:** Implemented
- **Classification:** Core Service
- **Source:** [`src/teddy_executor/core/services/plan_validator.py`](/src/teddy_executor/core/services/plan_validator.py)

## Purpose
Implements the `IPlanValidator` inbound port. It performs pre-flight validation of a parsed `Plan` by dispatching every action to an injected, action-specific validator and accumulating a complete list of errors. When an allow-list is supplied, actions outside the active mode's allow-list are rejected before dispatch.

## Consumers
- [`ExecutionOrchestrator`](./execution_orchestrator.md): Validates an approved plan before execution begins.
- [CLI Adapter](../../adapters/inbound/cli.md): Drives validation in the manual `execute` flow.

## Dependencies
- [`IFileSystemManager`](../ports/outbound/file_system_manager.md): Stored for the validator strategies that inspect paths.
- [`EditMatcher`](./edit_matcher.md): Consumed indirectly by the injected `EditActionValidator` strategy for EDIT similarity matching and ambiguity diagnostics.
- [`IActionValidator`](/src/teddy_executor/core/services/validation_rules/helpers.py): The injected strategy protocol exposing `can_validate` and `validate`.
- [`ValidationError`](/src/teddy_executor/core/services/validation_rules/helpers.py): The error DTO accumulated by `validate`.

## Class Invariants
- `injected_strategies`: The validator list arrives through the constructor; the service never instantiates strategies itself.
- `accumulate_never_raise`: `validate` collects errors from every action and never raises; an empty list means success.
- `side_effect_free`: Validation reads state but never mutates the filesystem.
- `mode_allow_list`: When `allowed_actions` is supplied, any non-`MESSAGE` action outside the set produces one `ValidationError` naming the action and the sorted allowed set (or `none`), and its per-action validators are skipped; `MESSAGE` stays subject only to its own rules. Omitting `allowed_actions` preserves `execute` behavior, permitting all seven actionable actions.

## Inbound Ports
- **`IPlanValidator`**: Exposes the single `validate(plan, context_paths=None, allowed_actions=None)` operation.

## Outbound Ports
- **`IFileSystemManager`**: Consumed indirectly through the injected validator strategies.

## Data Contracts
- **`Plan`** (`teddy_executor.core.domain.models.plan`): The validated object.
- **`IActionValidator`** (`validation_rules.helpers`): Strategy protocol with `can_validate(action_type)` and `validate(action, context_paths)`.
- **`ValidationError`** (`validation_rules.helpers`): Carries `message` and `file_path`; a mode rejection's message reads `Action '<ACTION>' is not allowed by the active action mode. Allowed actions: <sorted names|none>.`

## Operations

### `PlanValidator(file_system_manager, validators=None)`
- **Preconditions:** `file_system_manager` implements `IFileSystemManager`.
- **Postconditions:** Stores the manager and the validator list, defaulting to an empty list when `validators` is `None`.

### `validate(plan, context_paths=None, allowed_actions=None) -> List[ValidationError]`
- **Preconditions:** `plan` is a parsed `Plan`; `allowed_actions` is `None` (unrestricted `execute`) or the active mode's allow-list.
- **Postconditions:** Returns the accumulated `ValidationError` list. The method dispatches each action to the first injected validator whose `can_validate` matches; actions of type `research`, `prompt`, `invoke`, or `return` are accepted with no rules; a `message` action under `## Action Plan` yields a mutual-exclusivity error; any other unmatched action yields an unknown-action error. READ, MOVE, and DELETE tolerate an absent target when the action sets `Allow Missing: true`: the validator reports no error for the missing path while every other guard stays hard (a READ directory, an occupied move destination, a rename onto itself, a path outside the project root, and a non-empty directory delete that omits `Recursive: true`). Without the flag, a missing source or path is rejected. EDIT validation errors produced by the injected strategy carry the winning similarity score, the runner-up score, and the exact candidate count at four decimals, sourced from the matcher decision record; not-found errors carry the closest-match diff. An EDIT whose target is a directory yields a `ValidationError` naming the target rather than raising an uncaught `OSError`. A local READ whose target names a known-but-unsupported raster suffix (`.bmp`, `.tiff`, `.heic`, `.avif`) is rejected before the existence check, naming the offending suffix and the accepted set (PNG, JPEG, WebP, single-frame GIF), because the file name alone decides the format and failing early is cheaper than failing at the provider. When `allowed_actions` is supplied, a non-`MESSAGE` action outside the list yields one structured error naming the action and the sorted allowed set (or `none`) and skips that action's own validators; `MESSAGE` remains subject only to its own rules.
- **Exceptions:** None — failures are returned as errors, never raised.
