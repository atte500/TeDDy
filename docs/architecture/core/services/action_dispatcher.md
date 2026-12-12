# Component Design: ActionDispatcher
- **Status:** Implemented
- **Classification:** Core Service
- **Source:** [`src/teddy_executor/core/services/action_dispatcher.py`](/src/teddy_executor/core/services/action_dispatcher.py)

## Purpose
Resolves one validated `ActionData` object to an executable handler through the `ActionFactory`, runs it, normalizes the raw result, and returns a structured `ActionLog`. It isolates the execution loop from the concrete action implementations.

## Consumers
- [`ActionExecutor`](/src/teddy_executor/core/services/action_executor.py): Dispatches each action while a plan executes.
- [`TextualPlanReviewer`](../../adapters/inbound/textual_plan_reviewer.md): Executes a single action from the interactive reviewer.
- [Composition Root](/src/teddy_executor/container.py): Constructs the dispatcher and injects its factory.

## Dependencies
- **`IActionFactory`** (`teddy_executor.core.services.action_dispatcher`): The injected collaborator that creates action handlers. It is declared as a `Protocol` in this module, and its `create_action` operation accepts an optional `session_root` keyword so a handler can be built already knowing its cache scope.
- **`IFileSystemManager`** ([`file_system_manager.md`](../ports/outbound/file_system_manager.md)): Consulted for `path_exists` to decide whether an `Allow Missing` action's target is absent, so the skip decision is made before any adapter is built.

## Class Invariants
- `factory_driven`: The dispatcher never instantiates action handlers; every handler arrives through `IActionFactory`.
- `never_raises`: `dispatch_and_execute` catches every execution exception and records it as a `FAILURE` `ActionLog` whose `details` carry the raised reason, so a failed READ's fetch reason surfaces on the report's **Details:** line instead of hiding behind a success-shaped value.
- `parameter_normalization`: Markdown-friendly keys are remapped before execution (`file_path` to `path` for CREATE and EDIT; `source` and `resource` to `path` for READ; `source` and `destination` to `old_path` and `new_path` for MOVE, because the plan's own vocabulary would otherwise reach the port as unknown keywords), any key prefixed with `metadata_` is dropped, and `allow_missing` and `allow_failure` are both stripped so neither reaches an adapter.
- `tolerated_absence`: An `Allow Missing` action whose local target is absent yields a `SKIPPED` `ActionLog` naming the missing path before any adapter is built, so a plan can probe for an optional file. A URL READ is exempt and keeps its fetch-failure path, and a required target without the flag still dispatches, so the flag alone gates the skip.
- `message_logging_suppressed`: A `MESSAGE` action skips the informational progress logging.
- `message_persona_forwarded`: An `agent_name` reaches the handler only for a `MESSAGE` action whose name is a non-empty string, so the interactive ask header can name the persona that authored the message. Every other action type accepts no such keyword and would raise `TypeError`, and a blank or absent name leaves the handler kwargs unchanged so the product name frames the message.
- `scope_passthrough`: The optional `session_root` reaches `create_action` unchanged and is never derived here, so a remote READ handler inherits the scope its caller resolved, and a `None` scope keeps the uncached read.

## Inbound Ports
None — the dispatcher is a concrete service consumed directly by its callers.

## Outbound Ports
- **`IFileSystemManager`** ([`file_system_manager.md`](../ports/outbound/file_system_manager.md)): Consumed for `path_exists` to detect a tolerated absent target. Handler creation still routes through the internal `IActionFactory` protocol.

## Data Contracts
- **`ActionData`** (`teddy_executor.core.domain.models.plan`): The action to execute.
- **`ActionLog`** (`teddy_executor.core.domain.models.execution_report`): The recorded outcome.
- **`ActionStatus`** (`teddy_executor.core.domain.models.execution_report`): The per-action status enum.
- **`ShellOutput`** (`teddy_executor.core.domain.models.shell_output`): Read for `return_code` and `interrupted` when an action returns shell output.

## Operations

### `ActionDispatcher(action_factory, file_system_manager)`
- **Preconditions:** `action_factory` implements `IActionFactory` and `file_system_manager` implements `IFileSystemManager`.
- **Postconditions:** Stores the factory and the file-system port.

### `dispatch_and_execute(action_data, agent_name=None, session_root=None) -> ActionLog`
- **Preconditions:** `action_data` is a validated `ActionData`.
- **Postconditions:** Returns an `ActionLog`. An `Allow Missing` action whose local target is absent short-circuits to `SKIPPED` with `details` naming the missing path, before any adapter is built. Otherwise a dataclass result is converted with `asdict`; a string result from READ becomes `{"content": ...}`; a list result from EDIT becomes `{"similarity_scores": ...}`. A `ShellOutput` whose `interrupted` flag is set yields `ActionStatus.INTERRUPTED`; a non-zero `return_code` yields `FAILURE`; otherwise `SUCCESS`. A `MESSAGE` action dispatched with a non-empty `agent_name` carries that name in its execution params, so the handler's `ask_question` header names the persona; any other action type, or a blank name, leaves the kwargs untouched. The optional `session_root` is forwarded to `IActionFactory.create_action` unchanged, so a READ on a URL is built with the scope its caller resolved.
- **Exceptions:** None — every failure is captured in the returned `ActionLog`.
