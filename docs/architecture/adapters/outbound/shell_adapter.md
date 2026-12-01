# Component Design: ShellAdapter
- **Status:** Implemented
- **Classification:** Outbound Adapter
- **Source:** [`src/teddy_executor/adapters/outbound/shell_adapter.py`](/src/teddy_executor/adapters/outbound/shell_adapter.py)

## Purpose
Implements the `IShellExecutor` outbound port. It runs commands through the operating system shell, isolates each child process in its own process group, and returns a structured `ShellOutput` with sanitized, truncated output.

## Consumers
- [`ActionFactory`](../../core/services/action_factory.md): Binds the `execute` method to `EXECUTE` actions.
- [Composition Root](/src/teddy_executor/registries/infrastructure.py): Constructs the adapter with the command builder, the output line cap, and the shared interrupt guard.

## Dependencies
- **`ShellCommandBuilder`** (`teddy_executor.adapters.outbound.shell_command_builder`): Prepares the final command argument list and the shell flag.
- **`InterruptGuard`** (`teddy_executor.core.utils.interrupt_guard`): Optional shared guard polled while a command is in flight.
- **`truncate_lines`** (`teddy_executor.core.utils.string`): Applies the stdout tail cap.
- **`platform`** (`str`): Injected host platform the termination strategy branches on, so both the POSIX and the Windows arm are drivable on any test runner. Defaults to `sys.platform`.
- **`popen`** (`Callable[..., Any]`): The single injected process-spawn seam, used for the command itself and for the Windows tree kill, so a test observes, refuses, or hangs either without patching a module global. Defaults to `subprocess.Popen`.

## Class Invariants
- `poll_interval_constant`: `_POLL_INTERVAL_SECONDS` is a module-level code constant (`0.1`), not a configurable setting.
- `timeout_exit_code`: A timed-out command returns exit code `124`.
- `cwd_containment`: A relative `cwd` must resolve inside the project root, otherwise `execute` raises `ValueError`. Absolute paths pass through as explicit user choices.
- `output_sanitization`: Every `stdout` and `stderr` value is stripped of ANSI escape sequences before it is returned.
- `tail_truncation`: `stdout` is truncated at the tail to the effective line cap; `stderr` is never truncated.
- `process_group_isolation`: On POSIX the child runs in its own session (`setsid`), so a terminal SIGINT cannot reach it and a kill reaches the whole command tree.
- `tree_termination`: On Windows the whole command tree dies through `taskkill /F /T`, because a command carrying shell metacharacters is dispatched through `cmd.exe` and the program itself is therefore a grandchild: killing only the direct child leaves that grandchild holding the command's stdout pipe, so the drain after the kill never reaches EOF and the output already flushed is lost.
- `tree_kill_fallback`: When `taskkill` cannot be launched, reports a non-zero exit, or exceeds `_TASKKILL_TIMEOUT_SECONDS`, the direct child is killed instead, so the command still ends and the timeout is still reported.
- `single_termination_path`: `_handle_timeout` and the interrupt path both terminate through `_terminate_process_group`, so the platform strategy is stated once instead of duplicated.
- `single_spawn_seam`: Every process this adapter launches — the command itself and the Windows tree kill — goes through the one injected `popen` seam, so no code path resolves a spawn primitive from module globals at call time. A globally patched `subprocess.Popen` therefore cannot intercept behaviour the adapter owns, which is exactly how a tree kill routed through `subprocess.run` once broke an unrelated timeout test.
- `taskkill_timeout_constant`: `_TASKKILL_TIMEOUT_SECONDS` is a module-level code constant (`10.0`), not a configurable setting, under the same product decision as `_POLL_INTERVAL_SECONDS`: it bounds one recovery step, so a setting could turn a bounded wait into an unbounded one.
- `guard_optional`: When no interrupt guard is injected, `execute` keeps the legacy single blocking `communicate` path.
- `stream_decoding`: Child pipes are drained as raw bytes and decoded as UTF-8 first with a locale replacement fallback, so no reader thread can die on a codec mismatch.

## Inbound Ports
None — this is an outbound (driven) adapter.

## Outbound Ports
- **`IShellExecutor`**: The driven contract implemented by this adapter. See the [IShellExecutor design](../../core/ports/outbound/shell_executor.md).

## Data Contracts
- **`ShellOutput`** (`TypedDict`): `stdout: str`, `stderr: str`, `return_code: int`, `failed_command: NotRequired[str]`, `interrupted: NotRequired[bool]`. See the [ShellOutput design](../../core/domain/shell_output.md).
- **Configuration key:** `max_execute_lines` sets the default stdout line cap (`100`).

## Operations

### `execute(command, cwd=None, env=None, timeout=None, background=False, max_lines=None) -> ShellOutput`
- **Preconditions:** `command` is a non-empty string; a relative `cwd` resolves inside the project root.
- **Postconditions:** Returns a `ShellOutput`. In background mode it launches a detached process and returns its PID immediately. In synchronous mode it blocks until the child exits, the guard fires, or the timeout elapses. A non-zero exit carries the parsed `FAILED_COMMAND` marker when present, and an interactive-prompt failure is replaced with the standard detection message.
- **Exceptions:**
  - `ValueError`: Relative `cwd` escapes the project root.

### Internal helpers
`_validate_cwd` resolves and containment-checks the working directory. `_await_process` polls the guard between slices or blocks once. `_handle_timeout` terminates the command tree through `_terminate_process_group`, drains the pipes with a bounded `communicate`, tail-truncates whatever was captured to the effective line cap, and returns exit code `124`; a drain that never reaches EOF contributes no body, so the report carries only the warning. `_terminate_process_group` reaches the whole tree — `killpg` over the child's own session on POSIX, `taskkill /F /T` on Windows — and `_kill_windows_tree` owns the Windows argv, launching it through the injected `popen` seam and owning its direct-child fallback. `_decode_stream` converts each captured stream to text without raising. `_process_execution_results` sanitizes, truncates, and maps the raw output. `_detect_interactive_prompt` scans both streams for interactive-input patterns.
