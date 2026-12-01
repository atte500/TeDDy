"""MRE: does an untracked file reach its reviewer Context row as a `[U]` marker?

Drives the real `ContextService` over a real git work tree and renders each
resulting row through the same markup the reviewer tree parses, so the observed
label is the operator's label rather than a re-derivation of it.

Covered cases:
  * a modified tracked file,
  * an untracked file inside a tracked directory,
  * a file inside a brand-new (therefore untracked) directory.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "src"))

from teddy_executor.adapters.inbound.textual_plan_reviewer_helpers import (  # noqa: E402
    format_context_item_label,
)
from teddy_executor.adapters.outbound.system_environment_inspector import (  # noqa: E402
    SystemEnvironmentInspector,
)
from teddy_executor.core.services.context_service import ContextService  # noqa: E402


def _render(markup: str) -> str:
    """Render a label with the markup parser the reviewer tree uses.

    `Tree` parses str labels with `rich.text.Text.from_markup`, which reads a
    doubled opening bracket as one literal `[`. `Content.from_markup` rejects
    that same shape, so using it here would test a path production never takes.
    """
    from rich.text import Text

    return Text.from_markup(markup).plain


class _FakeFileSystem:
    def __init__(self, paths: list[str]) -> None:
        self._paths = paths

    def get_context_paths(self) -> list[str]:
        return list(self._paths)

    def is_dir(self, path: str) -> bool:
        return False

    def read_files_in_vault(self, paths: list[str]) -> dict[str, str]:
        return {p: f"content of {p}\n" for p in paths}

    def resolve_paths_from_files(self, files: list[str]) -> list[str]:
        return []

    def list_directory_recursive(self, path: str) -> list[str]:
        return []


class _FakeTree:
    max_depth = 3
    max_children = 20

    def generate_tree(self) -> str:
        return ""


class _FakeLlm:
    def get_text_token_count(self, text: str, model: str | None = None) -> int:
        return len(text.split())


class _FakeWeb:
    def fetch_many(self, urls: list[str], session_root: str | None = None) -> dict:
        return {}


def _git(root: Path, *args: str) -> None:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "probe",
        "GIT_AUTHOR_EMAIL": "probe@example.invalid",
        "GIT_COMMITTER_NAME": "probe",
        "GIT_COMMITTER_EMAIL": "probe@example.invalid",
    }
    subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, env=env
    )


def _build_repo(root: Path) -> None:
    """Create one repo holding all three status shapes under test."""
    _git(root, "init", "-q")
    (root / "tracked.md").write_text("original\n", encoding="utf-8")
    (root / "keptdir").mkdir()
    (root / "keptdir" / "kept.md").write_text("kept\n", encoding="utf-8")
    _git(root, "add", "tracked.md", "keptdir/kept.md")
    _git(root, "commit", "-qm", "seed")

    (root / "tracked.md").write_text("modified\n", encoding="utf-8")
    (root / "fresh.md").write_text("fresh\n", encoding="utf-8")
    (root / "freshdir").mkdir()
    (root / "freshdir" / "deep.md").write_text("deep\n", encoding="utf-8")


def main() -> None:
    workdir = Path(tempfile.mkdtemp(prefix="teddy-untracked-status-"))
    _build_repo(workdir)

    paths = ["tracked.md", "fresh.md", "freshdir/deep.md", "keptdir/kept.md"]
    inspector = SystemEnvironmentInspector()
    service = ContextService(
        file_system_manager=_FakeFileSystem(paths),
        repo_tree_generator=_FakeTree(),
        environment_inspector=inspector,
        llm_client=_FakeLlm(),
        web_content_service=_FakeWeb(),
    )

    original_cwd = os.getcwd()
    os.chdir(workdir)
    try:
        porcelain = inspector.get_git_status()
        context = service.get_context({"Session": paths}, include_tokens=True)
    finally:
        os.chdir(original_cwd)

    print("=== raw porcelain git status ===")
    print(porcelain or "<empty>")

    print("\n=== parsed map (_parse_git_status) ===")
    for key, value in service._parse_git_status(porcelain).items():
        print(f"  {key!r} -> {value!r}")

    print("\n=== ContextItem.git_status as rendered in the Context row ===")
    for item in context.items:
        label = format_context_item_label(item)
        print(f"  path={item.path!r} git_status={item.git_status!r}")
        print(f"    raw label: {label!r}")
        print(f"    rendered : {_render(label)!r}")

    print("\n=== marker verdict per case ===")
    for item in context.items:
        rendered = _render(format_context_item_label(item))
        start = rendered.find("[")
        marker = rendered[start : rendered.find("]", start) + 1] if start >= 0 else ""
        print(
            f"  path={item.path!r:24} git_status={item.git_status!r:5} "
            f"marker={marker or '<none>'}"
        )

    print("\n=== every status shape through the formatter ===")
    probe = context.items[0]
    for status in ["", " ", "M", "A", "D", "U", "??"]:
        label = format_context_item_label(
            replace(probe, path="probe.md", git_status=status)
        )
        print(f"  git_status={status!r:6} -> {_render(label)!r}")


if __name__ == "__main__":
    main()
