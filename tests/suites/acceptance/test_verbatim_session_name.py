"""Acceptance coverage for verbatim session names (Slice 00-57).

A name typed on the command line becomes the folder fragment exactly as given —
capitals, spaces and a dotted version included — and stays resolvable, while a
fragment that cannot be one portable path segment is rejected before the
operator is prompted and before anything appears under ``.teddy/sessions/``. An
empty positional name counts as absent, so it derives its folder from the
message instead of being validated.
"""

from datetime import datetime
from unittest.mock import Mock

from tests.harness.drivers.cli_adapter import CliTestAdapter
from tests.harness.drivers.plan_builder import MarkdownPlanBuilder
from tests.harness.setup.test_environment import TestEnvironment
from teddy_executor.core.ports.outbound import ILlmClient
from teddy_executor.core.ports.outbound.time_service import ITimeService

VERBATIM_NAME = "Auth 2.0 Rewrite"
VERBATIM_SESSION_DIR = f"20260417_120000-{VERBATIM_NAME}"
SLUGIFIED_SESSION_DIR = "20260417_120000-auth-rewrite"
EMPTY_NAME_SESSION_DIR = "20260417_120000-fix-parser"


def make_mock_response(content, model="gpt-4o"):
    mock_response = Mock()
    mock_response.model = model
    mock_response.cost = 0.0
    mock_message = Mock()
    mock_message.content = content
    mock_choice = Mock()
    mock_choice.message = mock_message
    mock_response.choices = [mock_choice]
    return mock_response


def setup_env(tmp_path):
    (tmp_path / ".git").mkdir(exist_ok=True)
    teddy_dir = tmp_path / ".teddy"
    teddy_dir.mkdir(exist_ok=True)
    (teddy_dir / "init.context").write_text("README.md", encoding="utf-8")
    (tmp_path / "README.md").write_text("# Test Project", encoding="utf-8")
    prompts_dir = teddy_dir / "prompts"
    prompts_dir.mkdir(exist_ok=True)
    (prompts_dir / "pathfinder.xml").write_text("<prompt/>", encoding="utf-8")


def prepare_adapter(tmp_path, monkeypatch):
    """Build the in-process CLI driver over a frozen clock and a scripted model."""
    env = TestEnvironment(monkeypatch, tmp_path).setup().with_real_interactor()
    env.with_tty(True)
    adapter = CliTestAdapter(monkeypatch, tmp_path)
    setup_env(tmp_path)

    plan = MarkdownPlanBuilder("Verbatim").add_execute("echo 1").build()
    env.get_service(ILlmClient).get_completion.return_value = make_mock_response(plan)

    fixed_now = datetime(2026, 4, 17, 12, 0, 0)
    mock_time = env.mock_port(ITimeService)
    mock_time.now.return_value = fixed_now
    mock_time.now_utc.return_value = fixed_now
    return adapter


def test_start_keeps_the_typed_name_as_the_folder_fragment(tmp_path, monkeypatch):
    """Scenario: a typed name becomes the folder fragment exactly as given."""
    adapter = prepare_adapter(tmp_path, monkeypatch)

    result = adapter.run_start([VERBATIM_NAME], input="prompt\ny\n")

    assert result.exit_code == 0
    sessions_root = tmp_path / ".teddy" / "sessions"
    session_root = sessions_root / VERBATIM_SESSION_DIR
    assert session_root.is_dir(), f"expected {VERBATIM_SESSION_DIR} in {sessions_root}"
    assert (session_root / "01" / "plan.md").exists()
    assert not (sessions_root / SLUGIFIED_SESSION_DIR).exists(), (
        "the typed name must not be slugified into a different folder"
    )


def test_resume_resolves_the_verbatim_name(tmp_path, monkeypatch):
    """Scenario: 'resume' finds a session by the name the developer typed."""
    adapter = prepare_adapter(tmp_path, monkeypatch)
    adapter.run_start([VERBATIM_NAME], input="prompt\ny\n")

    result = adapter.run_cli_command(["resume", VERBATIM_NAME], input="prompt\ny\n")

    assert result.exit_code == 0
    assert VERBATIM_NAME in result.stdout


def test_start_rejects_a_path_hostile_name(tmp_path, monkeypatch):
    """Scenario: a fragment that escapes the sessions root is refused outright."""
    adapter = prepare_adapter(tmp_path, monkeypatch)

    result = adapter.run_start(["../escape"], input="prompt\ny\n")

    output = f"{result.stdout}{result.stderr}"
    assert result.exit_code != 0
    assert "What are we working on?" not in output, output
    assert "Invalid session name" in output, output
    assert "'../escape'" in output, output
    assert not (tmp_path / "escape").exists()
    sessions_root = tmp_path / ".teddy" / "sessions"
    assert not sessions_root.exists() or not any(sessions_root.iterdir())


def test_start_derives_the_folder_from_the_message_when_the_name_is_empty(
    tmp_path, monkeypatch
):
    """Scenario: an empty positional name is absent, never an invalid name.

    The pre-prompt check mirrors ``_determine_session_name``'s truthiness test,
    so ``start "" -m "fix the parser"`` must fall through to the message-derived
    slug instead of rejecting a name the derivation never used.
    """
    adapter = prepare_adapter(tmp_path, monkeypatch)

    result = adapter.run_start(["", "-m", "fix the parser"], input="prompt\ny\n")

    output = f"{result.stdout}{result.stderr}"
    assert result.exit_code == 0, output
    assert "Invalid session name" not in output, output
    sessions_root = tmp_path / ".teddy" / "sessions"
    assert (sessions_root / EMPTY_NAME_SESSION_DIR).is_dir(), sorted(
        entry.name for entry in sessions_root.iterdir()
    )
