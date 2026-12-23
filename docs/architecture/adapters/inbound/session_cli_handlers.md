# Component Design: Session CLI Handlers
- **Status:** Implemented
- **Classification:** Inbound Adapter
- **Source:** [`src/teddy_executor/adapters/inbound/session_cli_handlers.py`](/src/teddy_executor/adapters/inbound/session_cli_handlers.py)

## Purpose
Implements the bodies of the `start`, `context`, and `resume` commands: it derives the session folder fragment, runs the startup preamble shared by both session entry points, gates API-key and editor setup, and enters the turn loop that drives the orchestrator. It also owns the session-detection helpers that tell a command whether it is running inside a session.

## Consumers
- [CLI Adapter](./cli.md): Routes `teddy start`, `teddy context`, and `teddy resume` into `handle_new_session`, `handle_context_gathering`, and `handle_resume_session` respectively.
- [`YamlConfigAdapter`](../../adapters/outbound/yaml_config_adapter.md): Receives the API key and editor selection this module persists during startup setup.
- [`ConsoleTooling`](../../adapters/outbound/console_tooling.md): Supplies editor and diff-viewer discovery for the setup prompt.
- [`SessionService`](../../core/services/session_service.md): Receives the derived folder fragment through `SessionOptions.name` and the CWD/slug lookups that resolve a resume target.

## Dependencies
- [`IConfigService`](../../core/ports/outbound/config_service.md): Reads and persists `llm.api_key`, the editor choice, and the `agents` overlay.
- [`IInitUseCase`](../../core/ports/inbound/init.md): Ensures the workspace is initialized before a session is created.
- [`IRunPlanUseCase`](../../core/ports/inbound/run_plan_use_case.md): Drives each turn of the session loop.
- [`ISessionManager`](../../core/ports/outbound/session_manager.md): Creates sessions, resolves names, reads the latest turn, and switches agents.
- ``Shared Path Utilities``: Supplies `validate_session_segment`, the one rule deciding whether a typed name can become a session folder fragment.
- [`ISessionRepository`](/src/teddy_executor/core/ports/outbound/session_repository.py): Loads and saves the latest turn's `meta.yaml` during resume.
- [`IGetContextUseCase`](../../core/ports/inbound/get_context_use_case.md): Assembles the `context` command's payload.
- [`ILlmClient`](../../core/ports/outbound/llm_client.md): Validated locally by the preflight so a misconfigured provider fails fast.
- [`IPromptManager`](/src/teddy_executor/core/ports/outbound/prompt_manager.py): Verifies an agent prompt exists before the session starts.
- [`IUserInteractor`](../../core/ports/outbound/user_interactor.md): Asks the opening question when no `-m` message was supplied.
- [`ISystemEnvironment`](../../core/ports/outbound/system_environment.md): Provides the `isatty()` signal that gates the opening prompt.
- [`IFileSystemManager`](../../core/ports/outbound/file_system_manager.md): Resolves the default `.teddy/*.context` entries outside a session.

## Class Invariants
- `verbatim_name_then_slug`: `_determine_session_name` returns a supplied name untouched, otherwise `slugify(message) or "session"`, otherwise `"session-auto"`, so `create_session` never receives an empty fragment.
- `name_validated_before_prompt`: When a positional name was typed, `validate_session_segment(name)` runs after the interactor resolves and before the opening prompt, so a name that can never become one portable path segment is rejected instead of prompting for an answer it has already made unusable. The guard is the truthiness test `if name:`, never a presence test, because an empty positional name is absent to `_determine_session_name` and must keep deriving its fragment from the message.
- `shared_startup_preamble`: Both entry points call `_run_startup_preamble`, whose order is fixed — workspace maintenance, then a separator blank, then `Checking configurations...`, then the cached update notice, then the preflight. Only `start` enables `workspace_maintenance` and `verbose_workspace`, so a resume never opens with an orphan blank or runs workspace repairs.
- `prompt_gates_on_presence`: The opening-message prompt fires only when `ISystemEnvironment.isatty()` is true. Without a terminal the run falls through to `EOFError`, which renders as the yellow not-started notice instead of an `Error:` line.
- `blank_message_means_omitted`: An empty or whitespace-only `-m` value is normalised to `None` before the pipeline guard, so `-m ""` prompts interactively rather than counting as a supplied message.
- `startup_error_rendering`: `_handle_startup_error` renders `EOFError` as the yellow not-started notice, a `ConfigurationError` with the config-path hint, and anything else as `Error: <error>`, always exiting 1.
- `api_key_before_client`: The API-key gate runs before `ILlmClient` is resolved, so the client's transient config-service instance reads the freshly persisted `.env` rather than a stale in-memory value.
- `session_detection_gate`: `detect_session_context` requires `history.context`, `resources.context`, `../session.context`, and `meta.yaml` to all exist; `detect_session_root` derives from it so the four-file rule lives in exactly one place and its scope map is never reused as a path source.
- `pipeline_exit_predicate`: `_should_exit_pipeline` short-circuits on `not pipeline`, so a non-pipeline run never touches `report.action_logs`.
- `communication_turn_predicate`: `_is_communication_turn` requires a `MESSAGE` action carrying non-empty details, mirroring the orchestrator's canonical predicate.
- `fresh_guardrail_budget`: The session loop's own counter restarts at 1 on every run, so a resumed session gets its full guardrail budget instead of one inflated by the turns it already spent.
- `broad_startup_catch`: Both entry points wrap their body in a bare `except Exception` handed to `_handle_startup_error`. This is broader than the `TeddyError` boundary standard and is scheduled for consolidation in Milestone 06.
- `mode_only_resume_recomposes`: A resume with `--mode` and no `-a` loads the latest turn's `agent_name` and calls `set_session_agent` for it through the same persona-switch seam, so the stored prompt advertises the new allow-list; a resume with neither flag writes no metadata and opens no prompt rewrite.

## Inbound Ports
None — the module exposes module-level functions rather than a protocol, and is called directly by the [CLI Adapter](./cli.md).

## Outbound Ports
- **`IConfigService`**, **`IInitUseCase`**, **`IRunPlanUseCase`**, **`ISessionManager`**, **`ISessionRepository`**, **`IGetContextUseCase`**, **`ILlmClient`**, **`IPromptManager`**, **`IUserInteractor`**, **`ISystemEnvironment`**, **`IFileSystemManager`**: Resolved from the container at call time and consumed as listed under Dependencies.

## Data Contracts
- **`SessionOptions`** (`teddy_executor.core.domain.models.session`): Built by `handle_new_session` from the derived fragment, the agent, the initial request, the additional context, the optional model, and an explicit `mode` selection.
- **Workspace-pull vocabulary** (`str` constants): `_GIT_PULL_TIMEOUT_SECONDS = 15`, one `_PULL_*_WARNING` text per skip or failure reason, `_PULL_UP_TO_DATE_NOTICE`, and `_IN_PROGRESS_GIT_MARKERS` naming the Git operations that suspend a pull.
- **Commit-hook shim vocabulary** (`str` constants): `_HOOK_TYPES = ("pre-commit", "post-commit")`, `_HOOK_IMPL_FLAG`, and `_HOOK_CONFIG_FLAG`, the values the installed shim forwards to pre-commit.
- **`_LOCAL_PLACEHOLDER_KEY`** (`str`): The dummy credential persisted for a local endpoint, so a developer-machine model never prompts for a real key.
- **`_EDITOR_SETUP_TIP`** (`str`): The one-time editor hint printed after a successful selection.
- **`ValueError`**: Raised for caller-side misuse — a pipeline run without `-m`, or an agent prompt that does not exist.
- **`EOFError`**: Raised when no message was supplied and no terminal is available to ask for one.
- **`ConfigurationError`**: Raised by the preflight when the LLM configuration reports errors.
- **`InvalidSessionNameError`**: Raised by the pre-prompt check for a typed name and propagated from `create_session` for a derived one; both paths call `validate_session_segment`, so they report the same reason.

## Operations

### `handle_new_session(container, name, agent, require_approval=True, no_copy=False, message=None, pipeline=False, additional_context=None, model=None, setup_editor=None, setup_api_key=None, mode=None, max_turns=None, max_cost=None) -> None`
- **Preconditions:** A pipeline run supplies a non-blank `message`. A blank `-m` is normalised to `None`, which then requires an attached terminal. A typed positional name is exactly one portable path segment, checked before the opening prompt fires.
- **Postconditions:** Ensures the workspace is initialized, runs the full startup preamble, echoes the resolved `Agent:`/`Model:` identity, derives the folder fragment, creates the session (passing any explicit `--mode` through `SessionOptions.mode`, which resolves the effective mode and composes the session-root prompt for its allow-list) echoing `Session created at: <path>`, and enters the shared session loop.
- **Exceptions:**
  - `ValueError`: Pipeline mode without a message, or an agent prompt that does not exist.
  - `EOFError`: No message was supplied and no terminal is attached to ask for one.
  - `ConfigurationError`: The preflight found invalid or missing configuration.
  - `InvalidSessionNameError`: A typed name or the derived fragment is not one portable path segment; a typed name fails before the opening prompt.
  - `UnknownModeError`: `--mode` or the configured `default_mode` names no built-in or configured mode.
  - All of the above are rendered by `_handle_startup_error` and converted into exit code 1.

### `handle_context_gathering(container, no_copy, additional_context=None, only=False) -> None`
- **Preconditions:** None.
- **Postconditions:** With `only`, the payload carries the explicit `-c` entries alone and no `Resource Contents` section when there are none. With `additional_context` and no session, the default `.teddy/*.context` entries are resolved and merged with an `Explicit` scope. The payload is formatted, then echoed and copied unless `no_copy` is set.
- **Exceptions:** None raised directly; adapter failures surface through the resolved services.

### `handle_resume_session(container, path=None, require_approval=True, no_copy=False, model=None, agent=None, message=None, pipeline=False, setup_editor=None, setup_api_key=None, mode=None, max_turns=None, max_cost=None) -> None`
- **Preconditions:** A resolvable session exists — by explicit path or slug, by the current working directory, or as the most recently modified session.
- **Postconditions:** Runs the preflight-only preamble, resolves the session name, clears the stale `actual_model`, echoes the effective identity, prints `Resuming session: .teddy/sessions/<name>`, records an explicit `--mode` on the latest turn (no metadata write when omitted), permanently switches the session's agent when `-a` was supplied, recomposes the session-root prompt for a mode-only switch through `set_session_agent`, and enters the shared session loop.
- **Exceptions:** Same rendering path as `handle_new_session`: `ValueError`, `ConfigurationError`, `UnknownModeError`/`StoredModeUnavailableError` (as `TeddyError`), and any other failure are reported by `_handle_startup_error` with exit code 1.

### `detect_session_context() -> Optional[Dict[str, Sequence[str]]]`
- **Preconditions:** None.
- **Postconditions:** Returns `{"History": [history.context], "Resources": [resources.context], "Session": [session.context]}` when the current directory holds `history.context`, `resources.context`, its parent holds `session.context`, and `meta.yaml` is present; otherwise `None`.
- **Exceptions:** None.

### `detect_session_root() -> Optional[str]`
- **Preconditions:** None.
- **Postconditions:** Returns the parent of the current directory when a session is detected, otherwise `None`. Delegates the four-file gate to `detect_session_context`, and deliberately does not return that function's scope map as a path source because `--only` and `-c` override it.
- **Exceptions:** None.
