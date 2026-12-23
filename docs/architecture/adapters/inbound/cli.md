# Component Design: CLI Adapter
- **Status:** Implemented
- **Classification:** Inbound Adapter
- **Source:** [`src/teddy_executor/__main__.py`](/src/teddy_executor/__main__.py)

## Purpose
The primary inbound (driving) adapter. It parses user commands with `Typer`, resolves use cases and services from the composition root, invokes them through inbound ports, and renders the resulting domain objects to standard output and the clipboard. It owns the process entry point, the shared session startup preamble, and the session execution loop. Helper logic lives in the sibling modules `cli_helpers.py`, `cli_formatter.py`, and `session_cli_handlers.py`.

## Consumers
- The end user, through the `teddy` command-line interface.

## Dependencies
- [`IRunPlanUseCase`](../../core/ports/inbound/run_plan_use_case.md): Drives the `execute` and session `resume` flows.
- [`IGetContextUseCase`](../../core/ports/inbound/get_context_use_case.md): Drives the `context` command.
- [`IInitUseCase`](../../core/ports/inbound/init.md): Runs auto-initialization and the `init` subcommands.
- [`IPlanValidator`](../../core/ports/inbound/plan_validator.md): Drives validation in the manual `execute` flow.
- [`ISessionManager`](../../core/ports/outbound/session_manager.md): Creates and resolves sessions.
- [`ISessionLoopGuard`](../../core/ports/outbound/session_loop_guard.md): Gates the session loop.
- [`IConfigService`](../../core/ports/outbound/config_service.md): Reads and persists settings during `init`, `start`, and `resume`, and reads `update.index_url` read-only during `update`.
- [`IMarkdownReportFormatter`](../../core/ports/outbound/markdown_report_formatter.md): Renders the execution report.
- [`ISystemEnvironment`](../../core/ports/outbound/system_environment.md): Reports TTY status for the setup gates and the `start` opening-prompt presence gate.
- `IPromptManager`: Serves the `get-prompt` command. It has no standalone port document.
- `InterruptGuard` and `IQuitKeyListener`: Resolved by both interruptible boundaries and handed to the shared `interrupt_scope` seam.

## Class Invariants
- `single_source_agent_resolution`: The effective agent is resolved only through `_resolve_agent(agent, pipeline)`; the flag is declared deferred so "passed" and "omitted" are distinguishable.
- `single_source_yolo_resolution`: The tri-state `--yolo/--no-yolo` flag resolves only through `_resolve_yolo(yolo, config_service)`, which falls back to `yolo_default` when unset.
- `pipeline_skips_review`: A `--pipeline` run skips the plan review and defaults to the `assistant` agent.
- `resume_agent_is_explicit`: `resume` is excluded from the pipeline agent default so it never silently switches an existing session's agent.
- `shared_startup_preamble`: `start` and `resume` run one shared preamble helper so their startup sequence cannot drift.
- `start_only_workspace_maintenance`: The shared preamble runs the workspace health checks and the workspace fast-forward only when `start` enables maintenance and never for `resume`.
- `start_only_workspace_banner`: The workspace banner lines and the separator blank print only on `start`; `resume` leaves them off so its first line is `Checking configurations...` with no orphan leading blank.
- `boundary_owns_interrupt_lifecycle`: Every boundary that can run an action enters the one shared `interrupt_scope` seam, which installs the SIGINT disposition, starts the quit-key listener, and releases both in `finally` on every exit path including a raised exit. The session loop and the stateless `execute` run are the two owners; neither installs a handler of its own, because two snapshots taken independently would restore each other's handler. A stateless run reports the drain as a notice on stderr while the report carries `INTERRUPTED`; the session loop additionally exits its turn loop.
- `setup_gates_are_tty_gated`: The API-key and editor prompts run only when a terminal is attached.
- `opening_prompt_requires_presence`: The `start` opening prompt runs only when `ISystemEnvironment.isatty()` reports a terminal; without one it exits with the no-input message instead of entering the ask loop.
- `shared_context_normalization`: `start` and `context` normalize the repeatable, comma-separated `-c/--context` option through one helper in `cli_helpers.py`.
- `update_resolves_read_only`: `teddy update` resolves `IConfigService` read-only and never calls `_ensure_project_initialized`, so a check cannot scaffold `.teddy/`; an absent or empty `update.index_url` falls back to the official endpoint.
- `update_source_resolves_before_spawn`: `_start_background_update_check(container)` resolves `update.index_url` before the daemon thread starts, so the thread receives a fixed URL and never touches the container.
- `explicit_flag_only_in_meta`: Only an explicit `--model` writes turn metadata, and it records `model_override`.
- `mode_flag_resolution`: `start`, `resume`, `execute`, and `get-prompt` accept `--mode <mode-name>`. An unknown mode is a `TeddyError`: `get-prompt` prints `Error: <message>` on stderr and exits 1, while `execute` still catches `(InvalidPlanError, NotImplementedError)` before `TeddyError` so a validation failure becomes a failure report.

## Inbound Ports
None — this is a driving adapter; it consumes inbound ports but exposes none.

## Outbound Ports
None declared directly — the adapter resolves use cases and services from the composition root and consumes them through their ports.

## Data Contracts
- **Commands:** `start`, `resume`, `init`, `execute`, `context`, `get-prompt`, `update`.
- **Flags:** `--agent`/`-a`, `--context`/`-c`, `--model`, `--mode`, `--yolo`/`-y`, `--no-yolo`/`-n`, `--message`/`-m`, `--pipeline`/`-p`, `--only`, `--no-copy`, `--experimental`.
- **Exit codes:** `0` on success; `1` on a startup error or a pipeline run missing `-m`; non-zero when any executed action fails.

## Operations

### `start(NAME, --agent, --context, --model, --yolo/--no-yolo, --message, --pipeline, --mode)`
- **Preconditions:** In pipeline mode, `--message` is required.
- **Postconditions:** Creates a session recording the resolved action mode, runs the shared startup preamble, triggers planning, and enters the session loop. An auto-named session is renamed to a slug of the first plan's H1 title. When `-m` is absent and a terminal is attached, the opening prompt asks `What are we working on?` and seeds the session with the answer.
- **Exceptions:** Exits with code 1 and the `Pipeline mode requires an initial message via -m/--message.` error when pipeline mode is invoked without `-m`. Exits with code 1 and the yellow `Session not started (no initial message).` notice when `-m` is absent and no terminal is attached.

### `resume([PATH|SLUG], --agent, --model, --message, --pipeline, --mode)`
- **Preconditions:** The target session exists.
- **Postconditions:** Resolves the session path-first then by slug, runs the shared preamble, and resumes the turn loop. `--message` injects the user's reply or next request without interactive prompting. A `--model` flag is recorded as `model_override` on the latest turn so every later turn uses it; a resume without the flag never writes a configuration-derived model, so a switched persona re-resolves. A `--mode` flag records the mode on the latest turn and recomposes the session-root prompt for the existing agent; a stored mode removed from configuration fails with a `TeddyError` naming `--mode`.
- **Exceptions:** `ValueError` when neither path nor slug resolution finds a session.

### `init()`
- **Postconditions:** Ensures the `.teddy/` directory, pre-warms heavy imports, and prints drift advice. Scaffolding only: the interactive API-key and editor setup runs at `teddy start` and `teddy resume`. Idempotent.

### `execute([PLAN_FILE], --yolo/--no-yolo, --no-copy, --mode)`
- **Preconditions:** A plan is supplied by a file argument or the clipboard.
- **Postconditions:** Validates the plan, then executes it, and prints the rendered report to stdout and the clipboard. With `--mode`, the stateless run validates actions against that mode's allow-list (or `default_mode` / `execute`) before dispatch and writes no session metadata.
- **Exceptions:** Returns a `VALIDATION_FAILED` report when validation fails; exits non-zero when any action fails.

### `context(-c/--context, --only, --no-copy)`
- **Preconditions:** `--only` requires at least one `-c` value.
- **Postconditions:** Gathers and prints the project context, copying it to the clipboard unless `--no-copy` is set. Repeatable `-c` values extend the default `init.context` set instead of replacing it. `--only` drops the defaults and exports the explicit values alone.
- **Exceptions:** Exits with the Click usage code 2 when `--only` is passed without any `-c` value.

### `get-prompt(PROMPT_NAME, --no-copy, --mode)`
- **Preconditions:** `PROMPT_NAME` names an available agent prompt.
- **Postconditions:** Prints the composed system prompt (agent content, separator, `MRP.md.j2` rendered with the active mode's allow-list).
- **Exceptions:** Prints an error to `stderr` and exits with code 1 when the prompt is unknown or the mode is unknown (`TeddyError`).

### `update(--experimental)`
- **Preconditions:** None — the command resolves configuration but never anchors or initializes a project.
- **Postconditions:** Resolves `update.index_url` through `IConfigService` read-only, fetches the latest version from the resolved source via `fetch_latest_version`, and prints either the upgrade hint or an already-latest line. `--experimental` widens the query to pre-releases (`stable_only=False`). Notification only: it never upgrades.
- **Exceptions:** Exits with code 1 and the configuration path hint when the config is invalid, through the same `ConfigurationError` path as other commands.

### Startup preamble helpers
`_run_health_checks`, `_run_cli_preflight_check`, `_start_background_update_check`, `_run_startup_preamble`, and `_handle_startup_error` implement the fixed startup sequence: the start-only workspace health checks and banner, the `Checking configurations...` line, drift and update notifications, the shared disable-footer, and the `Agent:`/`Model:` identity block.

`_run_startup_preamble` gates the workspace health checks and the fast-forward behind `workspace_maintenance`, which `start` enables and `resume` leaves off. It also forwards `verbose_workspace` to `_run_health_checks`, so `start` prints its two workspace green lines, its separator blank, and its fast-forward line while `resume` runs neither the repairs nor their banner. `Checking configurations...` is therefore the first line on `resume`, with no orphan leading blank. The editor validation preflight discovers and persists an editor when the session will read the terminal. `_start_background_update_check(container)` resolves `update.index_url` before the daemon thread spawns, so the thread receives a fixed URL and never touches the container.

### Context gathering helpers
`handle_context_gathering` in `session_cli_handlers.py` passes the session root into `get_context`. `detect_session_root()` is a sibling of `detect_session_context()` that shares its three-file gate: it returns `Path.cwd().parent` inside a session and `None` outside, where the session-agnostic partition applies. The scope map `detect_session_context()` returns cannot be reused, because `--only`/`-c` override it.
