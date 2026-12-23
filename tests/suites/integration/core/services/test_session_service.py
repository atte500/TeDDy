from datetime import datetime, timezone
from pathlib import Path
from teddy_executor.core.domain.models.session import SessionOptions
from teddy_executor.core.ports.outbound.session_manager import ISessionManager
from teddy_executor.core.ports.outbound.time_service import ITimeService


def _ledger_snapshot(session_dir: Path) -> dict[str, bytes]:
    """
    Snapshots a session's core ledger files for byte-identity assertions
    (session.context, agent prompt, and 01/meta.yaml).
    """
    return {
        "session.context": (session_dir / "session.context").read_bytes(),
        "developer.xml": (session_dir / "developer.xml").read_bytes(),
        "01/meta.yaml": (session_dir / "01" / "meta.yaml").read_bytes(),
    }


def test_transition_to_next_turn_handles_missing_split_manifests(tmp_path, container):
    """
    Scenario: Fix Session Service FileNotFoundError (Refactoring)
    Given a session transition is triggered.
    And the history.context and resources.context files are missing in the
    current turn directory.
    When SessionService.transition_to_next_turn is called.
    Then it MUST NOT raise a FileNotFoundError.
    And it MUST treat the missing files as an empty history and working set.
    """
    # Arrange
    service = container.resolve(ISessionManager)

    session_dir = tmp_path / ".teddy" / "sessions" / "test-session"
    turn_01_dir = session_dir / "01"
    turn_01_dir.mkdir(parents=True)

    # Setup required files for transition
    (turn_01_dir / "meta.yaml").write_text("turn_id: '01'")
    (turn_01_dir / "pathfinder.xml").write_text("<prompt>test</prompt>")

    # IMPORTANT: neither split manifest is created here

    plan_path = (turn_01_dir / "plan.md").as_posix()

    # Act
    # This should fail with FileNotFoundError in the current implementation
    next_turn_dir = service.transition_to_next_turn(plan_path)

    # Assert
    next_turn_path = Path(next_turn_dir)
    assert next_turn_path.exists()
    assert (next_turn_path / "history.context").exists()
    assert (next_turn_path / "resources.context").exists()

    # The history manifest should contain BOTH the plan and report from turn 01
    history_content = (next_turn_path / "history.context").read_text()
    assert ".teddy/sessions/test-session/01/plan.md" in history_content
    assert ".teddy/sessions/test-session/01/report.md" in history_content


def test_concurrent_session_creation_claims_distinct_root_and_preserves_sibling(
    tmp_path, monkeypatch, env
):
    """
    Scenario: Concurrent session creation (Wiring gate).

    Given a session root ".teddy/sessions/20260417_120000-feat-x" already
    exists with its full ledger,
    When create_session is invoked with the same name within the same second,
    Then the root ".teddy/sessions/20260417_120000-feat-x-2" is claimed
    atomically via exclusive creation,
    And the first session's session.context, prompt file, and 01/meta.yaml are
    byte-identical to before.
    """
    # Arrange
    env.workspace = tmp_path
    env.with_real_filesystem()
    monkeypatch.chdir(tmp_path)

    # Deterministic clock: both sessions share the same second.
    time_mock = env.mock_port(ITimeService)
    fixed_now = datetime(2026, 4, 17, 12, 0, 0)
    time_mock.now.return_value = fixed_now
    time_mock.now_utc.return_value = fixed_now.replace(tzinfo=timezone.utc)

    # Bootstrap the workspace: init.context + agent prompt (canonical source).
    (tmp_path / ".teddy" / "prompts").mkdir(parents=True)
    (tmp_path / ".teddy" / "init.context").write_text("README.md\n", encoding="utf-8")
    (tmp_path / ".teddy" / "prompts" / "developer.xml").write_text(
        "<prompt>developer</prompt>", encoding="utf-8"
    )

    # Pre-create the concurrent winner's session with its full ledger.
    sibling = tmp_path / ".teddy" / "sessions" / "20260417_120000-feat-x"
    (sibling / "01").mkdir(parents=True)
    (sibling / "session.context").write_text("README.md\n", encoding="utf-8")
    (sibling / "developer.xml").write_text(
        "<prompt>developer</prompt>", encoding="utf-8"
    )
    (sibling / "01" / "meta.yaml").write_text(
        "turn_id: '01'\nagent_name: 'developer'\n", encoding="utf-8"
    )
    before = _ledger_snapshot(sibling)

    # Act
    service = env.get_service(ISessionManager)
    result = service.create_session(
        SessionOptions(name="feat-x", agent_name="developer")
    )

    # Assert: the colliding creator claimed the next free root atomically and
    # all persistence landed on the claimed root.
    assert result == ".teddy/sessions/20260417_120000-feat-x-2"
    claimed = tmp_path / ".teddy" / "sessions" / "20260417_120000-feat-x-2"
    assert (claimed / "01" / "meta.yaml").is_file()
    assert (claimed / "session.context").is_file()
    assert (claimed / "developer.xml").is_file()

    # The concurrent winner's ledger is byte-identical to before.
    after = _ledger_snapshot(sibling)
    assert after == before


def test_transition_from_turn_99_to_100_stays_in_same_session(tmp_path, container):
    """
    Scenario: Single-folder sessions past the turn-99 boundary (Wiring gate).

    Given a session "feat-x" whose current turn directory is "99",
    When the session transitions to the next turn,
    Then ".teddy/sessions/feat-x/100/" is created in the SAME session folder,
    And NO "-2" continuation session root ("feat-x-2") is created.
    """
    # Arrange
    service = container.resolve(ISessionManager)

    session_dir = tmp_path / ".teddy" / "sessions" / "feat-x"
    turn_99_dir = session_dir / "99"
    turn_99_dir.mkdir(parents=True)
    (turn_99_dir / "meta.yaml").write_text("turn_id: '99'", encoding="utf-8")
    (turn_99_dir / "pathfinder.xml").write_text(
        "<prompt>test</prompt>", encoding="utf-8"
    )

    plan_path = (turn_99_dir / "plan.md").as_posix()

    # Act
    next_turn_dir = service.transition_to_next_turn(plan_path)

    # Assert: turn 100 lives in the SAME session folder as turn 99.
    next_turn_path = Path(next_turn_dir)
    assert next_turn_path.name == "100"
    assert next_turn_path.parent.name == "feat-x"
    assert (next_turn_path / "history.context").exists()

    # Assert: NO "-2" continuation session root was created.
    assert not (next_turn_path.parent.parent / "feat-x-2").exists()
