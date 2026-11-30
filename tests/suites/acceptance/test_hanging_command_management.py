import pytest
from tests.harness.setup.test_environment import TestEnvironment
from tests.harness.drivers.cli_adapter import CliTestAdapter
from tests.harness.drivers.plan_builder import MarkdownPlanBuilder


def test_global_timeout_enforcement(monkeypatch, tmp_path):
    """Scenario: Verifies that a command exceeding the global timeout is terminated."""
    TestEnvironment(monkeypatch, tmp_path).setup().with_real_shell().with_real_config()
    adapter = CliTestAdapter(monkeypatch, tmp_path)

    # 1. Setup a local config with a very short timeout
    teddy_dir = tmp_path / ".teddy"
    teddy_dir.mkdir(parents=True)
    config_file = teddy_dir / "config.yaml"
    config_file.write_text(
        "execute:\n  default_timeout_seconds: 0.1\n", encoding="utf-8"
    )

    # 2. Define a plan with a command that takes longer than 0.1 second
    plan = (
        MarkdownPlanBuilder("Hanging Plan")
        .add_execute(
            'python -c "import time; time.sleep(0.2)"', description="Hanging command"
        )
        .build()
    )

    # 3. Execute the plan.
    report = adapter.execute_plan(plan, user_input="y\n")

    # 4. Assertions
    assert "timed out" in report.stdout.lower()
    assert report.action_was_successful(0) is False


def test_timeout_captures_partial_output(monkeypatch, tmp_path):
    """Scenario: Verifies that partial output generated before a timeout is captured."""
    TestEnvironment(monkeypatch, tmp_path).setup().with_real_shell().with_real_config()
    adapter = CliTestAdapter(monkeypatch, tmp_path)

    # 1. Setup a local config whose timeout outlasts a cold interpreter start,
    # because the assertions below need the child to have printed before the
    # deadline fires.
    timeout_seconds = 2.0
    teddy_dir = tmp_path / ".teddy"
    teddy_dir.mkdir(parents=True, exist_ok=True)
    config_file = teddy_dir / "config.yaml"
    config_file.write_text(
        f"execute:\n  default_timeout_seconds: {timeout_seconds}\n", encoding="utf-8"
    )

    # 2. Define a plan with a command that prints then sleeps far past the
    # deadline, so a slow runner cannot let it finish and skip the timeout path.
    script = (
        "import sys, time; print('Partial progress'); sys.stdout.flush(); time.sleep(8)"
    )
    plan = (
        MarkdownPlanBuilder("Partial Output Plan")
        .add_execute(f'python -c "{script}"', description="Prints then hangs")
        .build()
    )

    # 3. Execute the plan.
    report = adapter.execute_plan(plan, user_input="y\n")

    # 4. Assertions
    entry = report.action_logs[0]
    assert "Partial progress" in entry.details.get("stdout", "")
    assert f"timed out after {timeout_seconds} seconds" in report.stdout.lower()
    assert "124" in report.stdout  # The exit code for timeout should be in the report


@pytest.mark.timeout(30)
def test_intentional_background_execution(monkeypatch, tmp_path):
    """Scenario: Verifies that a command can be run in the background."""
    TestEnvironment(monkeypatch, tmp_path).setup().with_real_shell()
    adapter = CliTestAdapter(monkeypatch, tmp_path)

    # The child writes this marker only after it finishes sleeping. An awaited
    # command therefore produces the marker before the plan returns, while a
    # detached command leaves it absent regardless of how slow the runner is.
    marker = tmp_path / "background-completed.txt"
    script = (
        "import pathlib, sys, time; time.sleep(5); "
        "pathlib.Path(sys.argv[1]).write_text('done', encoding='utf-8')"
    )
    plan = (
        MarkdownPlanBuilder("Background Plan")
        .add_execute(f'python -c "{script}" "{marker.as_posix()}"', background=True)
        .build()
    )

    report = adapter.execute_plan(plan, user_input="y\n")

    assert report.action_was_successful(0) is True
    assert "SUCCESS: Background process started with PID" in report.stdout
    assert not marker.exists(), (
        "background dispatch awaited the command instead of detaching it"
    )


@pytest.mark.timeout(5)
def test_explicit_timeout_override(monkeypatch, tmp_path):
    """Scenario: Verifies that a specific 'Timeout' in the action metadata overrides default."""
    TestEnvironment(monkeypatch, tmp_path).setup().with_real_shell()
    adapter = CliTestAdapter(monkeypatch, tmp_path)

    # 1. Setup a local config with a very short timeout (0.5s)
    teddy_dir = tmp_path / ".teddy"
    teddy_dir.mkdir(parents=True, exist_ok=True)
    config_file = teddy_dir / "config.yaml"
    config_file.write_text(
        "execute:\n  default_timeout_seconds: 0.5\n", encoding="utf-8"
    )

    # 2. Define a plan with an explicit timeout override (5s)
    plan = (
        MarkdownPlanBuilder("Timeout Override Plan")
        .add_execute(
            "python -c \"import time; time.sleep(0.3); print('Success')\"", timeout=5
        )
        .build()
    )

    # 3. Execute the plan.
    report = adapter.execute_plan(plan, user_input="y\n")

    # 4. Assertions
    assert report.action_was_successful(0) is True
    entry = report.action_logs[0]
    assert "Success" in entry.details.get("stdout", "")
