"""A deselection must actually leave the payload it was decided for.

A manifest entry naming a directory expands into many files, so a deselected
file beneath it was never named by any entry and cannot be removed by dropping
one. The decision is recorded as a single exclusion beside the untouched
directory entry, and resolution subtracts it.
"""

from teddy_executor.core.ports.inbound.get_context_use_case import IGetContextUseCase
from teddy_executor.core.ports.outbound.session_manager import ISessionManager
from tests.harness.setup.test_environment import TestEnvironment


def test_deselecting_a_covered_file_excludes_it_beside_the_directory(
    monkeypatch, tmp_path
):
    env = TestEnvironment(monkeypatch, tmp_path).setup()

    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "a.md").write_text("pruned body", encoding="utf-8")
    (docs / "b.md").write_text("sibling body", encoding="utf-8")

    session_dir = tmp_path / ".teddy" / "sessions" / "feat-x"
    turn_one = session_dir / "01"
    turn_one.mkdir(parents=True)
    session_context = session_dir / "session.context"
    session_context.write_text("docs/\n", encoding="utf-8")
    (turn_one / "history.context").write_text("", encoding="utf-8")
    (turn_one / "resources.context").write_text("", encoding="utf-8")
    (turn_one / "meta.yaml").write_text("turn_id: '01'\n", encoding="utf-8")

    env.get_service(ISessionManager).transition_to_next_turn(
        (turn_one / "plan.md").as_posix(), pruned_paths=["docs/a.md"]
    )

    entries = session_context.read_text(encoding="utf-8").splitlines()
    assert entries == ["docs/", "!docs/a.md"]

    context = env.get_service(IGetContextUseCase).get_context(
        context_files={"Session": entries}, include_tokens=False
    )
    assert context.scoped_paths["Session"] == ["docs/b.md"]
    assert "sibling body" in context.content
    assert "pruned body" not in context.content
