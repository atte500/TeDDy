"""Unit coverage: a timeout terminates the whole command tree.

``process.kill()`` terminates only the direct child. On Windows a command
carrying shell metacharacters is dispatched through ``cmd.exe``, so the program
itself is a grandchild that inherits the stdout pipe: killing only ``cmd.exe``
leaves the write end open, the drain after the kill never reaches EOF, and the
output already flushed is discarded — the run then reports a bare timeout
warning while the command keeps running detached. The adapter reaches the whole
tree with ``taskkill /T`` instead, which this suite drives through the injected
host platform and process-spawn seam rather than the operating system the suite
happens to run on.
"""

from __future__ import annotations

import subprocess
from typing import Any, List, Optional, Tuple, cast

from teddy_executor.adapters.outbound.shell_adapter import ShellAdapter

PARTIAL_OUTPUT = "Partial progress\n"


class _KillerProcess:
    """The ``taskkill`` process stand-in: waiting on it frees the tree."""

    def __init__(self, owner: "_ShellHostedProcess") -> None:
        self._owner = owner
        self.killed = False

    def wait(self, timeout: Optional[float] = None) -> int:
        self._owner.tree_killed = True
        return 0

    def kill(self) -> None:
        self.killed = True


class _HangingKillerProcess(_KillerProcess):
    """A ``taskkill`` that never returns, so the bound must expire."""

    def wait(self, timeout: Optional[float] = None) -> int:
        raise subprocess.TimeoutExpired("taskkill", timeout or 0)


class _RefusingKillerProcess(_KillerProcess):
    """A ``taskkill`` that runs but reports it could not kill the tree."""

    def wait(self, timeout: Optional[float] = None) -> int:
        return 128


class _ShellHostedProcess:
    """A ``cmd.exe`` stand-in whose stdout pipe closes only with its tree.

    It reproduces the shape the defect lives in: the pipe does not reach EOF
    when only the direct child dies, so ``communicate`` keeps timing out and the
    flushed output stays unreadable until the grandchild is gone.
    """

    def __init__(self, pid: int) -> None:
        self.pid = pid
        self.args = "python -c ..."
        self.tree_killed = False
        self.direct_child_killed = False
        self.kill_commands: List[List[str]] = []
        self.killer: Optional[_KillerProcess] = None
        self.drain_calls = 0

    def spawn_killer(self, command: List[str], **_kwargs: Any) -> _KillerProcess:
        """Stands in for the injected process-spawn seam: records the argv."""
        self.kill_commands.append(list(command))
        self.killer = _KillerProcess(self)
        return self.killer

    def spawn_hanging_killer(
        self, command: List[str], **_kwargs: Any
    ) -> _KillerProcess:
        """Spawns a ``taskkill`` that never returns."""
        self.kill_commands.append(list(command))
        self.killer = _HangingKillerProcess(self)
        return self.killer

    def spawn_refusing_killer(
        self, command: List[str], **_kwargs: Any
    ) -> _KillerProcess:
        """Spawns a ``taskkill`` that reports it could not kill the tree."""
        self.kill_commands.append(list(command))
        self.killer = _RefusingKillerProcess(self)
        return self.killer

    def communicate(self, timeout: Optional[float] = None) -> Tuple[str, str]:
        self.drain_calls += 1
        if not self.tree_killed:
            raise subprocess.TimeoutExpired(self.args, timeout or 0)
        return PARTIAL_OUTPUT, ""

    def kill(self) -> None:
        self.direct_child_killed = True


def _as_spawned_process(process: _ShellHostedProcess) -> subprocess.Popen:
    """Pass the stand-in where the adapter expects the spawned process.

    The double reproduces only the members the timeout path touches — its pid,
    its stdout drain and its own kill — so the stand-in relationship is stated
    once here instead of at every call site.
    """
    return cast(subprocess.Popen, process)


def test_a_windows_timeout_kills_the_tree_so_the_partial_output_survives() -> None:
    """
    Given a shell-hosted command whose tree keeps its stdout pipe open
    When it times out on Windows
    Then the adapter terminates the whole tree with ``taskkill /T``
    And the drain then reads the output the command already flushed
    """
    # Arrange
    process = _ShellHostedProcess(pid=4242)
    adapter = ShellAdapter(platform="win32", popen=process.spawn_killer)

    # Act
    result = adapter._handle_timeout(_as_spawned_process(process), 2.0)

    # Assert
    assert process.kill_commands == [["taskkill", "/F", "/T", "/PID", "4242"]]
    assert process.direct_child_killed is False, (
        "killing only the direct child loses the output its grandchild holds"
    )
    assert PARTIAL_OUTPUT.strip() in result["stdout"]
    assert result["return_code"] == ShellAdapter.TIMEOUT_EXIT_CODE


def test_an_unavailable_taskkill_still_terminates_the_direct_child() -> None:
    """
    Given a host where ``taskkill`` cannot be launched
    When a Windows command times out
    Then the direct child is killed rather than left running
    And the timeout is still reported, with its bare warning
    """
    # Arrange
    process = _ShellHostedProcess(pid=4243)

    def _missing_taskkill(command: List[str], **_kwargs: Any) -> Any:
        raise FileNotFoundError("taskkill")

    adapter = ShellAdapter(platform="win32", popen=_missing_taskkill)

    # Act
    result = adapter._handle_timeout(_as_spawned_process(process), 2.0)

    # Assert
    assert process.direct_child_killed is True
    assert result["stdout"] == "[ERROR: Command timed out after 2.0 seconds]"
    assert result["return_code"] == ShellAdapter.TIMEOUT_EXIT_CODE


def test_a_hanging_taskkill_is_killed_and_the_direct_child_falls_back() -> None:
    """
    Given a ``taskkill`` that never returns
    When a Windows command times out
    Then the tree kill is abandoned rather than waited on forever
    And the direct child is killed instead
    """
    # Arrange
    process = _ShellHostedProcess(pid=4245)
    adapter = ShellAdapter(platform="win32", popen=process.spawn_hanging_killer)

    # Act
    result = adapter._handle_timeout(_as_spawned_process(process), 2.0)

    # Assert
    assert process.killer is not None
    assert process.killer.killed is True, "a hung taskkill was left running"
    assert process.direct_child_killed is True
    assert result["stdout"] == "[ERROR: Command timed out after 2.0 seconds]"
    assert result["return_code"] == ShellAdapter.TIMEOUT_EXIT_CODE


def test_a_refused_taskkill_falls_back_to_the_direct_child() -> None:
    """
    Given a ``taskkill`` that runs but reports it could not kill the tree
    When a Windows command times out
    Then the direct child is killed rather than left running
    And the timeout is still reported
    """
    # Arrange
    process = _ShellHostedProcess(pid=4246)
    adapter = ShellAdapter(platform="win32", popen=process.spawn_refusing_killer)

    # Act
    result = adapter._handle_timeout(_as_spawned_process(process), 2.0)

    # Assert
    assert process.kill_commands == [["taskkill", "/F", "/T", "/PID", "4246"]]
    assert process.direct_child_killed is True
    assert result["stdout"] == "[ERROR: Command timed out after 2.0 seconds]"
    assert result["return_code"] == ShellAdapter.TIMEOUT_EXIT_CODE


def test_a_posix_timeout_never_shells_out_to_taskkill() -> None:
    """
    Given the anti-suicide guard's own process-group id
    When a command times out on POSIX
    Then no Windows tree kill is launched
    And the direct child is killed instead
    """
    # Arrange
    process = _ShellHostedProcess(pid=1)
    adapter = ShellAdapter(platform="darwin", popen=process.spawn_killer)

    # Act
    result = adapter._handle_timeout(_as_spawned_process(process), 2.0)

    # Assert
    assert process.kill_commands == []
    assert process.direct_child_killed is True
    assert result["return_code"] == ShellAdapter.TIMEOUT_EXIT_CODE
