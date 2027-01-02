# Component Design: SessionService
- **Status:** Implemented
- **Classification:** Core Service
- **Source:** [`src/teddy_executor/core/services/session_service.py`](/src/teddy_executor/core/services/session_service.py)

## Purpose
Implements the `ISessionManager` outbound port. It manages the on-disk lifecycle of sessions and turns: claiming session roots, bootstrapping turns, persisting metadata, and computing the next turn's context through the turn transition algorithm.

## Consumers
- [`SessionOrchestrator`](./session_orchestrator.md): Drives the turn transition algorithm.
- [`SessionPlanner`](./session_planner.md): Reads session state during interactive planning.
- [CLI Adapter](../../adapters/inbound/cli.md): Starts and resumes sessions.
- [Composition Root](/src/teddy_executor/container.py): Registers `SessionService` and binds it to `ISessionManager`.

## Dependencies
- [`IFileSystemManager`](../ports/outbound/file_system_manager.md): Performs directory and file operations.
- [`ISessionRepository`](/src/teddy_executor/core/ports/outbound/session_repository.py): Persists metadata and discovers turns.
- [`ITimeService`](/src/teddy_executor/core/ports/outbound/time_service.py): Supplies local and UTC timestamps.
- [`IPromptManager`](/src/teddy_executor/core/ports/outbound/prompt_manager.py): Resolves and composes agent prompts.
- [`IInitUseCase`](../ports/inbound/init.md): Ensures initialization before seeding context.
- [`IConfigService`](../ports/outbound/config_service.md): Reads the message-turn preservation toggle.

## Class Invariants
- `single_folder_lifetime`: A session keeps one folder for its lifetime; its name is fixed at creation.
- `verbatim_folder_fragment`: `options.name` is the final folder fragment and is never slugified here; deriving a slug from a message is the caller's job, so a typed `Auth 2.0 Rewrite` reaches the folder unchanged.
- `validate_before_claim`: The fragment is validated as exactly one portable path segment before any root is claimed — the check is `create_session`'s first statement and runs through the shared `validate_session_segment`, so the adapter's pre-prompt check and this one cannot disagree — leaving a rejected name with no directory and no path outside `.teddy/sessions/`.
- `exclusive_root_claim`: Session roots are claimed atomically, so concurrent creators never merge ledgers.
- `primitive_serialization`: All metadata is cast to primitive types before serialization.
- `model_override_is_the_resolution_input`: An explicit `--model` writes `model_override` at session creation and is carried across turns; `model` records the per-turn effective value and is never a resolution input.
- `robust_context_read`: A missing or unreadable `history.context` or `resources.context` is treated as empty.
- `usage_schema_seeded`: `_initialize_meta_data` seeds all four `TURN_USAGE_META_KEYS` to `0`, so turn 1 always carries the complete usage schema instead of a missing key.
- `usage_accumulation`: `_persist_next_meta` accumulates each counter as the carried total plus this turn's own count, coercing each operand independently through the pure `_as_usage_count` helper, so a junk contribution counts as zero without resetting a valid running total.
- `coverage_aware_pruning`: `_prune_context_paths` never tests a deselected path for literal membership, because a file a directory or nested manifest pulled in was named by no entry and dropping an entry would also drop its siblings. An explicit entry naming the path is removed first, and one exclusion is added if and only if a surviving entry would otherwise re-include it. Coverage is measured over positive entries only, an existing exclusion the pruner did not decide is preserved byte-identical, the next turn's `history.context` and `resources.context` and the session's `session.context` all go through the same shared `prune_context_entries`, every expansion is gated on a non-empty pruned list, and per-file exclusions are never compressed into a directory exclusion.
- `failed_action_context_admission`: A SUCCESS action admits its target as before, and a FAILURE action admits its target only when re-reading it could help — a failed EDIT and a failed remote-URL READ are admitted so the next plan can re-apply the change and render the recorded `--- FETCH FAILED: <reason> ---` marker, while a failed CREATE contributes nothing (no file was written) and a failed local or line-scoped READ is excluded because re-reading it would only fail again at assembly. A URL clears `is_valid_path` via the http/https exemption, so the marker renders at no network cost; SKIPPED and PENDING contribute nothing and the line-range guard stays separate.
- `mode_persistence`: `create_session` resolves the action mode (`options.mode`, then `default_mode`, then `execute`) and writes `mode` on turn 01; `_persist_next_meta` carries `mode` into every successor turn.

## Inbound Ports
None — the service implements an outbound port and is consumed through `ISessionManager`.

## Outbound Ports
- **`ISessionManager`**: The implemented contract; see Operations for the exposed behavior.

## Data Contracts
- **`SessionOptions`** (`teddy_executor.core.domain.models.session`): The session creation DTO; `name` is the final single-segment folder fragment, kept verbatim, and `mode` carries an explicit `--mode` selection.
- **`InvalidSessionNameError`** (`teddy_executor.core.domain.models.exceptions`): Raised by `validate_session_segment` when `options.name` cannot serve as one portable path segment, and propagated unchanged; carries the rejected `fragment` and the `reason`.
- **`SessionState`** (`Enum` with string values): `EMPTY`, `PENDING_PLAN`, `COMPLETE_TURN`.
- **`ExecutionReport`** (`teddy_executor.core.domain.models`): Carried into `transition_to_next_turn`.
- **`TURN_USAGE_META_KEYS`** (`teddy_executor.core.ports.outbound.session_manager`): The four usage counters seeded to `0` on turn 1 and accumulated on each transition.

## Operations

### `create_session(options) -> str`
- **Preconditions:** `options.name` is exactly one portable path segment: non-empty, free of `..` traversal, path separators, the Windows-reserved characters, control characters, and a trailing dot or space. A message-derived name arrives already slugified. The check runs through the shared `validate_session_segment` as the method's first statement, and the CLI adapter runs the same rule before its opening prompt.
- **Postconditions:** Atomically claims `<YYYYmmdd_HHMMSS>-<options.name>` with the fragment kept verbatim, bootstraps Turn 1, seeds `session.context`, resolves the action mode and records its name as `mode` on turn 01, writes the composed system prompt rendered for that mode's allow-list, records an explicit `options.model` as `model_override`, and returns the claimed root path.
- **Exceptions:**
  - `InvalidSessionNameError`: `options.name` cannot serve as one portable path segment; raised before any directory is claimed.
  - `UnknownModeError`: The explicit `options.mode` or the configured `default_mode` names no built-in or configured mode.

### `get_session_state(session_name) -> tuple[SessionState, str]`
- **Preconditions:** The session exists.
- **Postconditions:** Returns the state derived from the latest turn and the latest turn path.

### `transition_to_next_turn(plan_path, execution_report=None, turn_cost=0.0, is_validation_failure=False, pruned_paths=None) -> str`
- **Preconditions:** `plan_path` points to the current turn's plan.
- **Postconditions:** Creates the next turn directory within the same session, prunes and re-seeds context, persists cumulative cost and accumulates the cumulative usage counters, carries `mode`, `model_override`, `model`, `actual_model`, `provider`, and `images_unsupported` forward, and returns the next directory path. Before the fork, every successful `MOVE` or `DELETE` log rewrites the live `history.context`, `resources.context`, and `session.context` entries — a moved path becomes its new name and its whole subtree follows, a removed path and everything beneath its prefix disappears — so no manifest ever points at a path the turn renamed or deleted. Only the live manifests are rewritten, and only when a rewrite changes something, because archived session directories are history and an unlisted path must leave the session manifest byte-identical.

### `load_turn_meta(turn_dir) -> dict` and `save_turn_meta(turn_dir, data) -> None`
- **Preconditions:** None, and `turn_dir` exists respectively.
- **Postconditions:** Loads or persists the turn's `meta.yaml` through the repository seam.

### `set_session_agent(session_name, agent_name) -> None`
- **Preconditions:** The session exists.
- **Postconditions:** Updates the session's agent, resolves the session's stored mode from the loaded turn metadata before saving, recomposes the session-root prompt for the new agent with that mode's allow-list (`force_recompose=True`), and removes stale prompt files.
- **Exceptions:**
  - `StoredModeUnavailableError`: The session's stored mode no longer exists in configuration; raised before any partial metadata write.
