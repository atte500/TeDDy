"""Tests for the Tee utility class.

This module provides the test infrastructure (fixtures and helpers) for testing
the Tee context manager in io.py, as well as reusable tools for integration
tests that verify history.log creation in SessionOrchestrator.
"""

from __future__ import annotations

import io
import sys
import tempfile
from pathlib import Path
from typing import Iterator

import pytest

from teddy_executor.core.utils.io import Tee, presentation_stream


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def tee_log_path() -> Iterator[Path]:
    """Create a temporary file path for the Tee log file.

    The file is created in a system temp directory and cleaned up after
    the test completes.
    """
    with tempfile.NamedTemporaryFile(
        suffix=".log", mode="w", encoding="utf-8", delete=False
    ) as f:
        path = Path(f.name)
    yield path
    # Cleanup
    if path.exists():
        path.unlink()


@pytest.fixture
def captured_stdout() -> Iterator[io.StringIO]:
    """Provide a StringIO that temporarily replaces sys.stdout.

    This allows tests to capture what would have been printed to the real
    stdout without side effects.
    """
    original = sys.stdout
    fake = io.StringIO()
    sys.stdout = fake
    yield fake
    sys.stdout = original


@pytest.fixture
def captured_stderr() -> Iterator[io.StringIO]:
    """Provide a StringIO that temporarily replaces sys.stderr.

    This allows tests to capture what would have been printed to the real
    stderr without side effects.
    """
    original = sys.stderr
    fake = io.StringIO()
    sys.stderr = fake
    yield fake
    sys.stderr = original


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def assert_log_contains(log_path: Path, expected: str) -> None:
    """Assert that the log file at *log_path* contains the string *expected*."""
    content = log_path.read_text(encoding="utf-8")
    assert expected in content, (
        f"Expected log to contain:\n  {expected!r}\nActual log content:\n  {content}"
    )


def assert_log_does_not_contain(log_path: Path, unexpected: str) -> None:
    """Assert that the log file at *log_path* does NOT contain *unexpected*."""
    content = log_path.read_text(encoding="utf-8")
    assert unexpected not in content, (
        f"Expected log NOT to contain:\n  {unexpected!r}\n"
        f"Actual log content:\n  {content}"
    )


def assert_tee_restores_streams(tee: Tee) -> None:
    """Assert that after Tee context manager exits, sys.stdout and sys.stderr are restored to their original objects.

    This helper uses the Tee inside a with-block and verifies:
    - Inside the block: streams are replaced
    - After the block: streams are restored to their originals
    """
    original_stdout = sys.stdout
    original_stderr = sys.stderr

    with tee:
        assert sys.stdout is not original_stdout, "Tee should replace sys.stdout"
        assert sys.stderr is not original_stderr, "Tee should replace sys.stderr"

    assert sys.stdout is original_stdout, "sys.stdout not restored after Tee exit"
    assert sys.stderr is original_stderr, "sys.stderr not restored after Tee exit"


# ---------------------------------------------------------------------------
# Tee Unit Tests
# ---------------------------------------------------------------------------


class TestTee:
    """Unit tests for the Tee context manager class."""

    def test_tee_basic_stdout(
        self, tee_log_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Verify Tee duplicates stdout writes to the log file."""
        test_message = "Hello, stdout!\n"
        with open(tee_log_path, "a", encoding="utf-8") as log_file:
            with Tee(log_file):
                sys.stdout.write(test_message)

        # Original stdout (via capsys) should have the message
        captured = capsys.readouterr()
        assert captured.out == test_message, (
            f"Expected stdout to contain {test_message!r}, got {captured.out!r}"
        )
        # Log file should have the message
        assert_log_contains(tee_log_path, test_message)

    def test_tee_basic_stderr(
        self, tee_log_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Verify Tee duplicates stderr writes to the log file."""
        test_message = "Hello, stderr!\n"
        with open(tee_log_path, "a", encoding="utf-8") as log_file:
            with Tee(log_file):
                sys.stderr.write(test_message)

        captured = capsys.readouterr()
        assert captured.err == test_message, (
            f"Expected stderr to contain {test_message!r}, got {captured.err!r}"
        )
        assert_log_contains(tee_log_path, test_message)

    def test_tee_flush_propagation(
        self, tee_log_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Verify that flush() on the Tee writer flushes both original and log file."""
        test_message = "Test flush\n"
        with open(tee_log_path, "a", encoding="utf-8") as log_file:
            with Tee(log_file):
                # Write to sys.stdout (which is the Tee writer) and flush directly
                sys.stdout.write(test_message)
                sys.stdout.flush()

        # After flush, content should be in both
        captured = capsys.readouterr()
        assert captured.out == test_message, (
            f"Expected capsys to contain {test_message!r}, got {captured.out!r}"
        )
        assert_log_contains(tee_log_path, test_message)

    def test_tee_isatty_forwarding(self, tee_log_path: Path) -> None:
        """Verify that isatty() on the Tee writer returns the same as original stdout."""
        original_isatty = sys.stdout.isatty()
        with open(tee_log_path, "a", encoding="utf-8") as log_file:
            with Tee(log_file):
                tee_isatty = sys.stdout.isatty()
        assert tee_isatty == original_isatty, (
            f"Expected isatty() to return {original_isatty}, got {tee_isatty}"
        )

    def test_tee_context_manager_restore(self, tee_log_path: Path) -> None:
        """Verify that sys.stdout and sys.stderr are restored after Tee exits."""
        original_stdout = sys.stdout
        original_stderr = sys.stderr

        with open(tee_log_path, "a", encoding="utf-8") as log_file:
            with Tee(log_file):
                assert sys.stdout is not original_stdout
                assert sys.stderr is not original_stderr

        assert sys.stdout is original_stdout, "sys.stdout not restored"
        assert sys.stderr is original_stderr, "sys.stderr not restored"

    def test_tee_exception_safety_file_open_failure(
        self, tee_log_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Verify that if the log file cannot be opened, no exception propagates and streams are unchanged."""
        original_stdout = sys.stdout
        original_stderr = sys.stderr

        # Pass None to simulate file open failure (Tee handles None gracefully)
        with Tee(None):
            sys.stdout.write("This should go only to original stdout\n")

        # Streams should be unchanged
        assert sys.stdout is original_stdout, (
            "sys.stdout was modified after file open failure"
        )
        assert sys.stderr is original_stderr, (
            "sys.stderr was modified after file open failure"
        )
        # Original stdout should contain our message (via capsys)
        captured = capsys.readouterr()
        assert captured.out == "This should go only to original stdout\n"

    def test_tee_writer_fileno_returns_file_descriptor(
        self, tee_log_path: Path
    ) -> None:
        """Regression test: _TeeWriter.fileno() must return a valid file descriptor.

        Python's TextIO protocol includes fileno() as an expected method.
        Without it, any code calling .fileno() on Tee-wrapped streams (e.g.,
        terminal introspection, prompt_toolkit, os.isatty) raises AttributeError.
        This test asserts that the method exists and returns an int.
        """
        with open(tee_log_path, "a", encoding="utf-8") as log_file:
            with Tee(log_file):
                # Act: call fileno() on Tee-wrapped streams
                stdout_fd = sys.stdout.fileno()
                stderr_fd = sys.stderr.fileno()

        # Assert: fileno() returns valid file descriptors
        assert isinstance(stdout_fd, int), (
            f"Expected sys.stdout.fileno() to return an int, got {type(stdout_fd)}"
        )
        assert isinstance(stderr_fd, int), (
            f"Expected sys.stderr.fileno() to return an int, got {type(stderr_fd)}"
        )
        # stdout is typically 1, stderr is typically 2
        assert stdout_fd >= 0, (
            f"Expected non-negative file descriptor for stdout, got {stdout_fd}"
        )
        assert stderr_fd >= 0, (
            f"Expected non-negative file descriptor for stderr, got {stderr_fd}"
        )


class TestPresentationStream:
    """Unit tests for ``presentation_stream``, the mirror-unwrapping helper.

    ``Tee`` replaces ``sys.stdout`` and ``sys.stderr`` with a mirroring writer
    for the whole turn, so a console that resolves its file late would draw its
    animation into ``history.log``. The helper exposes the terminal behind that
    mirror, which is what lets no caller import the private writer class.
    """

    def test_a_mirrored_stream_unwraps_to_the_terminal_behind_it(
        self, tee_log_path: Path
    ) -> None:
        terminal_before = sys.stderr

        with open(tee_log_path, "a", encoding="utf-8") as log_file:
            with Tee(log_file):
                mirror = sys.stderr
                assert mirror is not terminal_before, (
                    "Tee should have replaced sys.stderr with its mirroring writer"
                )

                # Act
                terminal = presentation_stream(mirror)

        # Assert: the terminal behind the mirror is the stream Tee replaced.
        assert terminal is terminal_before

    def test_a_plain_stream_passes_through_unchanged(self) -> None:
        stream = io.StringIO()

        # Act
        same = presentation_stream(stream)

        # Assert: a run without a Tee keeps drawing on the very stream it owns,
        # so an unmirrored console stays byte-identical.
        assert same is stream


class TestTeeHandlerRestoration:
    """Regression test: after Tee exit, root logger handlers must not reference closed files.

    The bug: Tee.__enter__ replaces root logger handlers with a new StreamHandler(sys.stderr)
    (where sys.stderr is the Tee proxy). Tee.__exit__ restores sys.stderr and closes the log_file
    but does NOT restore the original handlers. Post-exit logging hits the old Tee proxy with its
    closed log_file, causing 'I/O operation on closed file' errors.
    """

    def test_no_io_error_on_closed_file_after_tee_exit(self, capsys):
        """After Tee exit, logging must not produce 'I/O operation on closed file' in stderr."""
        import logging
        import sys
        import tempfile
        from pathlib import Path
        from teddy_executor.core.utils.io import Tee

        logger = logging.getLogger("regression_test_handler_restore")

        # Save original root handler state
        original_handlers = logging.root.handlers[:]

        try:
            # Set up a baseline root logger handler (simulates __main__.py setup)
            # We must force=True to override any existing basicConfig
            logging.basicConfig(
                level=logging.INFO,
                format="%(message)s",
                handlers=[logging.StreamHandler(sys.stderr)],
                force=True,
            )

            # Create a temporary log file for Tee
            with tempfile.NamedTemporaryFile(
                mode="w", suffix=".log", delete=False
            ) as tmp:
                log_path = Path(tmp.name)

            # Install Tee (simulates session environment)
            log_file = open(log_path, "a", encoding="utf-8")
            tee = Tee(log_file)
            tee.__enter__()

            # Log a message during Tee (should work - baseline)
            logger.info("DURING_TEE_MESSAGE")

            # Exit Tee (log_file closed, but handlers should be restored in fixed version)
            tee.__exit__(None, None, None)

            # Now log after Tee exit, capture stderr for the error pattern
            # Use capsys's ability to capture stderr
            logger.info("AFTER_TEE_MESSAGE")

            # Collect stderr output
            stderr = capsys.readouterr().err

            # The bug would produce 'I/O operation on closed file' in stderr
            assert "I/O operation on closed file" not in stderr, (
                f"Detected 'I/O operation on closed file' in stderr after Tee exit. "
                f"Root logger handlers still reference closed Tee stream.\n"
                f"stderr snippet: {stderr[:500]}"
            )

        finally:
            # Restore root handler state
            logging.root.handlers = original_handlers
            # Clean up temp file
            log_path.unlink(missing_ok=True)

    def test_handler_state_restored_after_tee_exit(self):
        """After Tee exit, root logger handlers must be the original ones (not Tee StreamHandler)."""
        import logging
        import sys
        import tempfile
        from pathlib import Path
        from teddy_executor.core.utils.io import Tee
        from teddy_executor.core.utils.io import _TeeWriter

        # Save original state
        original_handlers = logging.root.handlers[:]

        try:
            # Set up a baseline handler
            logging.basicConfig(
                level=logging.INFO,
                format="%(message)s",
                handlers=[logging.StreamHandler(sys.stderr)],
                force=True,
            )

            # Install Tee
            with tempfile.NamedTemporaryFile(
                mode="w", suffix=".log", delete=False
            ) as tmp:
                log_path = Path(tmp.name)
            log_file = open(log_path, "a", encoding="utf-8")
            tee = Tee(log_file)
            tee.__enter__()

            # Exit Tee
            tee.__exit__(None, None, None)

            # After Tee: handlers should be restored
            post_tee_handlers = list(logging.root.handlers)

            # Assert: handlers restored (same count, but StreamHandler instances may differ;
            # the key is that no handler has a _TeeWriter as stream)
            for handler in post_tee_handlers:
                if isinstance(handler, logging.StreamHandler):
                    assert not isinstance(handler.stream, _TeeWriter), (
                        f"Handler {handler} still has _TeeWriter stream after Tee exit"
                    )

        finally:
            logging.root.handlers = original_handlers
            log_path.unlink(missing_ok=True)
