import locale
import os
import subprocess  # nosec
import sys
import time
from typing import Optional, Dict, List, Any, Callable, cast

from teddy_executor.core.domain.models.shell_output import ShellOutput
from teddy_executor.core.ports.outbound.shell_executor import IShellExecutor
from teddy_executor.adapters.outbound.shell_command_builder import ShellCommandBuilder
from teddy_executor.core.utils.string import truncate_lines

import re

# How often the shell adapter polls the interrupt guard while a command is in
# flight, so a bare `q`/Ctrl+C terminates the running process promptly. A code
# constant (not configurable) per explicit product decision.
_POLL_INTERVAL_SECONDS = 0.1

# How long a Windows tree kill may take before the direct child is killed
# instead. A code constant (not configurable) per the same product decision: it
# bounds a recovery step rather than a preference, so a setting could turn a
# bounded wait into an unbounded one.
_TASKKILL_TIMEOUT_SECONDS = 10.0


class ShellAdapter(IShellExecutor):
    TIMEOUT_EXIT_CODE = 124
    INTERACTIVE_PROMPT_MESSAGE = "FAILURE: Interactive prompt detected"

    def __init__(
        self,
        command_builder: ShellCommandBuilder = None,  # type: ignore
        max_execute_lines: int = 100,
        interrupt_guard: Any = None,
        platform: Optional[str] = None,
        popen: Optional[Callable[..., Any]] = None,
    ):
        self._command_builder = command_builder or ShellCommandBuilder()
        self.max_execute_lines = max_execute_lines
        # One spawn seam covers every process this adapter launches: the command
        # itself and the Windows tree kill. Resolving a spawn primitive from a
        # module global mid-logic would let a globally patched `subprocess.Popen`
        # intercept behaviour the adapter owns.
        self._popen = popen or subprocess.Popen
        # The host platform is injected so both the POSIX and the Windows
        # termination branch are drivable on any runner, as an
        # ambient-environment gate must be.
        self._platform = platform or sys.platform
        # Optional two-phase interrupt guard (Bug 58 Option B): when injected, an
        # in-flight command is terminated promptly on a user interrupt; when
        # absent (None) the legacy single blocking communicate() is used, so
        # guard-less construction sites keep their exact prior behaviour.
        self._interrupt_guard = interrupt_guard
        self._poll_interval_seconds = _POLL_INTERVAL_SECONDS

    def _sanitize_output(self, text: str) -> str:
        """Strips ALL ANSI escape sequences to prevent playback corruption and garbled reports."""
        if not text:
            return text
        # Remove Operating System Commands (like window title changes)
        text = re.sub(r"\x1b\][^\x07\x1b]*?(?:\x07|\x1b\\)", "", text)
        # Remove all CSI escape sequences (including colors, cursor moves, alt-screens)
        text = re.sub(r"\x1b\[[0-9;?><\$]*[a-zA-Z]", "", text)
        return text

    def _decode_stream(self, data: bytes | str | None) -> str:
        """Decode one captured child stream to text without raising.

        Text payloads from test doubles pass through untouched. Raw bytes
        decode as UTF-8 first, so identical UTF-8 streams yield identical
        text on every platform. A stream that is not valid UTF-8 falls back
        to the locale codec with replacement, which keeps native Windows
        child output readable and never kills a reader thread.
        Universal-newline normalisation preserves the previous text-mode
        contract.
        """
        if data is None:
            return ""
        if isinstance(data, str):
            return data
        try:
            decoded = data.decode("utf-8")
        except UnicodeDecodeError:
            decoded = data.decode(locale.getpreferredencoding(False), errors="replace")
        return decoded.replace("\r\n", "\n").replace("\r", "\n")

    def _validate_cwd(self, cwd: Optional[str]) -> str:
        """Validates and resolves the working directory."""
        project_root = os.path.realpath(os.getcwd())
        if not cwd:
            return project_root

        if os.path.isabs(cwd):
            # Absolute paths are explicit user choices; skip project root check.
            return os.path.realpath(cwd)

        validated_cwd = os.path.realpath(os.path.join(project_root, cwd))

        if not validated_cwd.startswith(project_root):
            raise ValueError(
                f"Validation failed: `cwd` path '{cwd}' resolves to '{validated_cwd}', which is outside the project directory '{project_root}'."
            )
        return validated_cwd

    def _log_debug_pre_execution(
        self, command: str, command_args: str | List[str], cwd: str, use_shell: bool
    ):
        if os.getenv("TEDDY_DEBUG"):  # pragma: no cover
            print("--- ShellAdapter Debug ---", file=sys.stderr)
            print(f"Platform: {sys.platform}", file=sys.stderr)
            print(f"Original command: {command!r}", file=sys.stderr)
            print(f"Tokenized/Command args: {command_args}", file=sys.stderr)
            print(f"CWD: {cwd}", file=sys.stderr)
            print(f"Shell: {use_shell}", file=sys.stderr)
            print("--------------------------", file=sys.stderr)

    def _log_debug_result(self, result: subprocess.CompletedProcess):
        if os.getenv("TEDDY_DEBUG"):  # pragma: no cover
            print("--- ShellAdapter Result ---", file=sys.stderr)
            print(f"Return Code: {result.returncode}", file=sys.stderr)
            print(f"STDOUT:\n{result.stdout}", file=sys.stderr)
            print(f"STDERR:\n{result.stderr}", file=sys.stderr)
            print("---------------------------", file=sys.stderr)

    def _log_debug_error(self, error: Exception):
        if os.getenv("TEDDY_DEBUG"):  # pragma: no cover
            print("--- ShellAdapter Error ---", file=sys.stderr)
            print(f"Error: {error}", file=sys.stderr)
            print("--------------------------", file=sys.stderr)

    def _restore_terminal_state(self):
        """Hard-resets terminal state to clear corruption from killed TUIs."""
        if "PYTEST_CURRENT_TEST" in os.environ:
            return  # Prevent terminal corruption during test suite execution

        reset_seq = "\x1b[?1000l\x1b[?1003l\x1b[?1049l\x1b[?25h"
        # 1. Attempt to write directly to the controlling terminal (bypasses pipes)
        try:
            with open("/dev/tty", "w", encoding="utf-8") as tty:
                tty.write(reset_seq)
                tty.flush()
        except OSError:
            pass

        # 2. Fallback to stdout/stderr if /dev/tty is unavailable but they are TTYs
        if sys.stdout.isatty():
            sys.stdout.write(reset_seq)
            sys.stdout.flush()
        elif sys.stderr.isatty():
            sys.stderr.write(reset_seq)
            sys.stderr.flush()

    def _prepare_subprocess_kwargs(
        self, use_shell: bool, cwd: str, env: Dict[str, str]
    ) -> Dict[str, Any]:
        """Prepares the keyword arguments for subprocess.Popen."""
        kwargs: Dict[str, Any] = {
            "shell": use_shell,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            # Use PIPE instead of DEVNULL to provide a valid file descriptor for
            # Python 3.14.2's C-level initialization. The pipe is closed
            # immediately after Popen so children see EOF on reads.
            "stdin": subprocess.PIPE,
            # Bytes mode: the pipes are drained undecoded, so no reader
            # thread can die on a codec mismatch. Each stream is decoded
            # explicitly by _decode_stream after the wait.
            "cwd": cwd,
            "env": env,
        }
        if sys.platform != "win32":
            import signal

            # ISOLATION: Severing stdin from the TTY is required to prevent SIGTTIN
            # suspension when running in a new process group.
            # WINDOWS (best-effort): win32 has no POSIX process-group equivalent,
            # so a terminal Ctrl+C may still reach the child. Graceful handling
            # is flag-based only; the second-signal force-kill is the escape
            # hatch for hung children.

            def preexec_fn():
                # Create a new session to detach from controlling terminal.
                # This causes /dev/tty access (e.g. getpass.getpass) to fail fast.
                if hasattr(os, "setsid"):
                    os.setsid()
                else:
                    os.setpgrp()
                # Prevent OS from suspending background process group when querying TTY
                signal.signal(signal.SIGTTOU, signal.SIG_IGN)
                signal.signal(signal.SIGTTIN, signal.SIG_IGN)

            kwargs["preexec_fn"] = preexec_fn
        return kwargs

    def _handle_timeout(
        self,
        process: subprocess.Popen,
        timeout: float,
        max_lines: Optional[int] = None,
    ) -> ShellOutput:
        """Handles a subprocess timeout by terminating the process and gathering output."""
        self._terminate_process_group(process)

        try:
            # Give the OS a moment to close pipes naturally after SIGKILL.
            raw_stdout, raw_stderr = process.communicate(timeout=0.5)
        except subprocess.TimeoutExpired:
            raw_stdout, raw_stderr = "", ""
        stdout = self._decode_stream(raw_stdout)
        stderr = self._decode_stream(raw_stderr)

        sanitized_stderr = self._sanitize_output(stderr) or ""
        if self._detect_interactive_prompt(sanitized_stderr, stdout):
            return {
                "stdout": self.INTERACTIVE_PROMPT_MESSAGE,
                "stderr": sanitized_stderr,
                "return_code": self.TIMEOUT_EXIT_CODE,
            }

        self._log_debug_error(Exception(f"TimeoutExpired: {timeout} seconds"))
        warning = f"[ERROR: Command timed out after {timeout} seconds]"
        if stdout:
            effective_max_lines = (
                max_lines if max_lines is not None else self.max_execute_lines
            )
            truncated_body = truncate_lines(
                self._sanitize_output(stdout),
                max_lines=effective_max_lines,
                direction="tail",
                action_type="execute",
            )
            combined_stdout = f"{warning}\n{truncated_body}".strip()
        else:
            combined_stdout = warning
        return {
            "stdout": combined_stdout,
            "stderr": sanitized_stderr,
            "return_code": self.TIMEOUT_EXIT_CODE,
        }

    def _terminate_process_group(self, process: subprocess.Popen) -> None:
        """Terminate the whole command tree the child started.

        On POSIX the child runs in its own session (``preexec_fn`` ->
        ``os.setsid()``), so its process-group id equals its pid and ``killpg``
        reaches every process the command spawned. Windows has no process-group
        kill, so the tree is killed with ``taskkill /T``: a shell-hosted command
        leaves the program itself as a grandchild of ``cmd.exe``, and killing
        only the direct child leaves that grandchild running while it still
        holds the command's stdout pipe.
        """
        if self._platform == "win32":
            self._kill_windows_tree(process)
            return
        import signal

        try:
            # Anti-suicide guard: never signal our own process group.
            if not isinstance(process.pid, int) or process.pid <= 1:
                process.kill()
            else:
                os.killpg(process.pid, signal.SIGKILL)
        except OSError:
            pass

    def _kill_windows_tree(self, process: subprocess.Popen) -> None:
        """Kill a Windows command tree, falling back to the direct child.

        The tree must die before the timeout handler drains the pipes, because a
        surviving grandchild keeps the stdout write end open and the output the
        command already flushed unreadable. ``taskkill`` can be missing, refuse
        the kill, or hang, in which case the direct child is killed instead:
        less than the whole tree, but the command still ends.
        """
        try:
            killer = self._popen(
                ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            process.kill()
            return
        try:
            return_code = killer.wait(timeout=_TASKKILL_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            killer.kill()
            process.kill()
            return
        if return_code != 0:
            process.kill()

    def _await_process(
        self, process: subprocess.Popen, timeout: Optional[float]
    ) -> tuple[str, str, bool]:
        """Await the child, polling the interrupt guard between slices.

        Returns ``(stdout, stderr, interrupted)``. With no injected guard the
        call is a single blocking ``communicate`` (legacy behaviour). With a
        guard, the wait is sliced by the poll-interval constant so a set drain
        flag terminates the in-flight child's isolated process group and returns
        its partial output promptly (``interrupted=True``).
        """
        guard = self._interrupt_guard
        if guard is None:
            comm_res = process.communicate(timeout=timeout)
            raw_stdout, raw_stderr = cast(tuple[bytes | str, bytes | str], comm_res)
            return (
                self._decode_stream(raw_stdout),
                self._decode_stream(raw_stderr),
                False,
            )

        poll_interval = self._poll_interval_seconds
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            if guard.interrupted.is_set():
                self._terminate_process_group(process)
                try:
                    comm_res = process.communicate(timeout=1.0)
                    raw_stdout, raw_stderr = cast(
                        tuple[bytes | str, bytes | str], comm_res
                    )
                except subprocess.TimeoutExpired:
                    raw_stdout, raw_stderr = "", ""
                return (
                    self._decode_stream(raw_stdout),
                    self._decode_stream(raw_stderr),
                    True,
                )
            slice_timeout: float = poll_interval
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(process.args, timeout or 0)
                slice_timeout = min(poll_interval, remaining)
            try:
                comm_res = process.communicate(timeout=slice_timeout)
                raw_stdout, raw_stderr = cast(tuple[bytes | str, bytes | str], comm_res)
                return (
                    self._decode_stream(raw_stdout),
                    self._decode_stream(raw_stderr),
                    False,
                )
            except subprocess.TimeoutExpired:
                continue

    def _process_execution_results(
        self,
        stdout: str,
        stderr: str,
        return_code: int,
        max_lines: Optional[int] = None,
    ) -> ShellOutput:
        """Processes the raw execution results into a structured ShellOutput."""
        sanitized_stdout = self._sanitize_output(stdout)

        effective_max_lines = (
            max_lines if max_lines is not None else self.max_execute_lines
        )
        truncated_stdout = truncate_lines(
            sanitized_stdout,
            max_lines=effective_max_lines,
            direction="tail",
            action_type="execute",
        )

        output: ShellOutput = {
            "stdout": truncated_stdout,
            "stderr": self._sanitize_output(stderr),
            "return_code": return_code,
        }

        marker = "FAILED_COMMAND: "
        if marker in stderr:
            for line in stderr.splitlines():
                if marker in line:
                    failed_cmd = line.split(marker)[1].strip()
                    # On Windows, we sometimes have to unescape carets or handle quote swaps
                    # that were forced by the cmd /c wrapper.
                    if sys.platform == "win32":
                        failed_cmd = failed_cmd.replace("^^", "^")
                    output["failed_command"] = failed_cmd
                    break

        # Dual-channel interactive detection (post-execution)
        if return_code != 0 and self._detect_interactive_prompt(stderr, stdout):
            output["stdout"] = self.INTERACTIVE_PROMPT_MESSAGE
            output["stderr"] = ""
            return output

        # Heuristic: Windows silent exit with code 1 and empty output => likely interactive
        if sys.platform == "win32" and return_code == 1 and not stdout and not stderr:
            output["stdout"] = self.INTERACTIVE_PROMPT_MESSAGE
            output["stderr"] = ""
            return output

        return output

    @staticmethod
    def _detect_interactive_prompt(stderr: str, stdout: str = "") -> bool:
        """
        Detect if a command failure was due to an interactive prompt
        by checking both stderr and stdout for common patterns.
        """
        patterns = [
            "EOFError",
            "input(",
            "is not a TTY",
            "not a tty",
            "stdin is not a terminal",
            "read error",
            "Input/output error",
            "Inappropriate ioctl",
            "Input required",
            "Unexpected EOF",
            "cannot read input",
        ]
        combined = f"{stdout}\n{stderr}"
        return any(p in combined for p in patterns)

    def _run_subprocess(  # noqa: PLR0913
        self,
        command_args: str | List[str],
        use_shell: bool,
        cwd: str,
        env: Dict[str, str],
        timeout: Optional[float] = None,
        background: bool = False,
        max_lines: Optional[int] = None,
    ) -> ShellOutput:
        """Executes the command in a subprocess and handles errors."""
        try:
            if background:
                # Mirrors spawn_editor() in textual_plan_reviewer_editor.py:
                # on Windows, detach fire-and-forget background spawns from the
                # parent console (start_new_session is POSIX-only and is
                # silently ignored there, so without this flag background
                # children could mutate our console input mode mid-prompt).
                background_kwargs: dict = {}
                if sys.platform == "win32":
                    background_kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
                process = self._popen(  # nosec B602
                    command_args,
                    shell=use_shell,  # nosec B604
                    cwd=cwd,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                    **background_kwargs,
                )
                return {
                    "stdout": f"[SUCCESS: Background process started with PID {process.pid}]",
                    "stderr": "",
                    "return_code": 0,
                }

            kwargs = self._prepare_subprocess_kwargs(use_shell, cwd, env)
            process = self._popen(command_args, **kwargs)  # nosec

            # Note: stdin is subprocess.PIPE (not DEVNULL) to provide a valid file
            # descriptor for Python 3.14.2's C-level initialization. We do NOT close
            # the stdin pipe here — communicate() internally flushes stdin before
            # reading output, so closing stdin prematurely causes:
            #   ValueError: I/O operation on closed file.
            # communicate() handles the pipe EOF naturally when the subprocess finishes.
            # No input data is written to the pipe, so children see empty stdin.

            try:
                stdout, stderr, interrupted = self._await_process(process, timeout)
            except subprocess.TimeoutExpired:
                return self._handle_timeout(process, timeout or 0, max_lines=max_lines)

            self._log_debug_result(
                subprocess.CompletedProcess(
                    args=command_args,
                    returncode=process.returncode,
                    stdout=stdout,
                    stderr=stderr,
                )
            )

            output = self._process_execution_results(
                stdout, stderr, process.returncode, max_lines=max_lines
            )
            if interrupted:
                output["interrupted"] = True
            return output
        except (FileNotFoundError, OSError) as e:
            self._log_debug_error(e)
            return {
                "stdout": "",
                "stderr": str(e),
                "return_code": getattr(e, "errno", 1),
            }

    # jscpd:ignore-start
    def execute(  # noqa: PLR0913  # Signature fixed by the IShellExecutor port.
        self,
        command: str,
        cwd: Optional[str] = None,
        env: Optional[Dict[str, str]] = None,
        timeout: Optional[float] = None,
        background: bool = False,
        max_lines: Optional[int] = None,
    ) -> ShellOutput:
        # jscpd:ignore-end
        """Executes a command via subprocess, returning ShellOutput."""
        current_cwd = self._validate_cwd(cwd)
        current_env = os.environ.copy()
        if env:
            current_env.update(env)

        # Directives (cd, export) are now pre-processed by the parser.
        # The adapter's responsibility is to execute a single, final command.

        command_args, use_shell = self._command_builder.prepare(command)
        self._log_debug_pre_execution(command, command_args, current_cwd, use_shell)
        result = self._run_subprocess(
            command_args,
            use_shell,
            current_cwd,
            current_env,
            timeout=timeout,
            background=background,
            max_lines=max_lines,
        )

        return result
