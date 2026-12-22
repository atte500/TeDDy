import re
from pathlib import Path
from typing import Any, List, Optional
from typer.testing import CliRunner, Result
from teddy_executor.__main__ import app
from tests.harness.observers.report_parser import ReportParser


class CliTestAdapter:
    """
    Primary Driving Adapter in the Test Harness Triad.
    Wraps the CLI execution and provides structured observers.
    """

    def __init__(self, monkeypatch, cwd: Path, runner: Optional[Any] = None):
        self._runner = runner if runner is not None else CliRunner()
        self._monkeypatch = monkeypatch
        self._cwd = cwd
        self._mock_editor_output: Optional[str] = None

    def set_mock_editor_output(self, content: str) -> None:
        """Sets the content that will be 'returned' by the external editor mock."""
        self._mock_editor_output = content

    def _strip_ansi(self, text: str) -> str:
        """Removes ANSI escape sequences from text."""
        ansi_escape = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
        return ansi_escape.sub("", text)

    def run_cli_command(
        self, args: List[str], cwd: Optional[Path] = None, input: Optional[str] = None
    ) -> Result:
        """Executes a CLI command in the specified workspace (defaults to self._cwd)."""
        target_cwd = cwd or self._cwd
        env = {}
        if self._mock_editor_output:
            env["TEDDY_TEST_MOCK_EDITOR_OUTPUT"] = self._mock_editor_output

        with self._monkeypatch.context() as m:
            m.chdir(target_cwd)
            result = self._runner.invoke(app, args, input=input, env=env)

            if result.stdout:
                # Normalize output by stripping ANSI codes for reliable matching.
                # Since Result.stdout is a property, we patch the instance's class.
                normalized = self._strip_ansi(result.stdout)
                result.__class__ = type(
                    "NormalizedResult",
                    (result.__class__,),
                    {"stdout": property(lambda s: normalized)},
                )

            return result

    def run_get_prompt(self, prompt_name: str, mode: Optional[str] = None) -> Result:
        """Runs the 'get-prompt' command, optionally under ``mode``."""
        args = ["get-prompt", prompt_name]
        if mode:
            args.extend(["--mode", mode])
        args.append("--no-copy")
        return self.run_cli_command(args)

    def run_execute_with_plan(
        self,
        plan_content: str,
        cwd: Optional[Path] = None,
        input: Optional[str] = None,
        require_approval: bool = False,
        extra_args: Optional[List[str]] = None,
        mode: Optional[str] = None,
    ) -> Result:
        """
        Executes a plan via the '--plan-content' bypass and returns the Result.
        """
        args = ["execute"]
        if mode:
            args.extend(["--mode", mode])
        args.extend(["--no-copy", "--plan-content", plan_content])
        if not require_approval:
            args.append("--yolo")
        if extra_args:
            args.extend(extra_args)
        return self.run_cli_command(args, cwd=cwd, input=input)

    def run_command(self, args: List[str], input: Optional[str] = None) -> Result:
        """Legacy alias for run_cli_command."""
        return self.run_cli_command(args, input=input)

    def run_start(
        self, args: List[str], input: Optional[str] = None, mode: Optional[str] = None
    ) -> Result:
        """Runs the 'start' command, optionally under ``mode``."""
        command = ["start"]
        if mode:
            command.extend(["--mode", mode])
        command.extend(args)
        return self.run_cli_command(command, input=input)

    def run_resume(
        self,
        path: Optional[str] = None,
        no_copy: bool = True,
        require_approval: bool = True,
        input: Optional[str] = None,
        extra_args: Optional[List[str]] = None,
        mode: Optional[str] = None,
    ) -> Result:
        """Runs the 'resume' command, optionally under ``mode``."""
        args = ["resume"]
        if mode:
            args.extend(["--mode", mode])
        if path:
            args.append(path)
        if no_copy:
            args.append("--no-copy")
        if not require_approval:
            args.append("--yolo")
        if extra_args:
            args.extend(extra_args)
        return self.run_cli_command(args, input=input)

    def execute_plan(
        self,
        plan_content: str,
        user_input: Optional[str] = None,
        require_approval: bool = False,
        extra_args: Optional[List[str]] = None,
        mode: Optional[str] = None,
    ) -> ReportParser:
        """
        Executes a plan via the '--plan-content' bypass and returns a structured ReportParser.
        """
        result = self.run_execute_with_plan(
            plan_content,
            input=user_input,
            require_approval=require_approval,
            extra_args=extra_args,
            mode=mode,
        )

        if result.exception:
            import click

            if not isinstance(result.exception, (SystemExit, click.exceptions.Exit)):
                # Re-raise the exception to help debug test failures
                raise result.exception

        # Combine stdout and stderr so ReportParser can see both the summary and the report.
        return ReportParser(result.stdout + result.stderr)
