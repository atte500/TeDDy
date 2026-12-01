"""Probe: the porcelain shapes a ContextItem path can be joined against.

A Context row receives a badge only when the path the context carries equals a
key the porcelain parser produced, so any shape where git's own output text
differs from that path is a candidate cause. This probe drives the real
`ContextService.get_context` over a real work tree holding one file per shape
and prints, per path, the porcelain lines git emitted and the code the row
received.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "src"))

from teddy_executor.adapters.outbound.system_environment_inspector import (  # noqa: E402
    SystemEnvironmentInspector,
)


def _context_service_class(impl: str):
    """Resolve the `ContextService` under test: production or its replica.

    The replica is the production module with only the join changed, so running
    this one probe against both selects the fix's effect instead of a rewrite.
    """
    if impl == "replica":
        from replica_context_service import ContextService

        return ContextService
    from teddy_executor.core.services.context_service import ContextService

    return ContextService


CASES = [
    ("tracked.md", "modified tracked file"),
    ("staged.md", "staged new file"),
    ("removed.md", "deleted tracked file"),
    ("fresh.md", "untracked file in a tracked directory"),
    ("freshdir/deep.md", "file in a brand-new directory"),
    ("a/b/c/nested.md", "file in nested brand-new directories"),
    ("tädy.md", "non-ASCII tracked file, modified"),
    ("with space.md", "tracked file whose name carries a space"),
]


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
        return 0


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
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, env=env)


def _build_repo(root: Path) -> None:
    """Create one work tree holding every status and path shape under test."""
    _git(root, "init", "-q")
    seeded = ["tracked.md", "removed.md", "tädy.md", "with space.md"]
    for name in seeded:
        (root / name).write_text("original\n", encoding="utf-8")
    _git(root, "add", *seeded)
    _git(root, "commit", "-qm", "seed")

    (root / "tracked.md").write_text("modified\n", encoding="utf-8")
    (root / "removed.md").unlink()
    (root / "tädy.md").write_text("ümlaut\n", encoding="utf-8")
    (root / "with space.md").write_text("spaced edit\n", encoding="utf-8")

    (root / "staged.md").write_text("staged\n", encoding="utf-8")
    _git(root, "add", "staged.md")

    (root / "fresh.md").write_text("fresh\n", encoding="utf-8")
    (root / "freshdir").mkdir()
    (root / "freshdir" / "deep.md").write_text("deep\n", encoding="utf-8")
    (root / "a" / "b" / "c").mkdir(parents=True)
    (root / "a" / "b" / "c" / "nested.md").write_text("nested\n", encoding="utf-8")


def main(impl: str) -> None:
    workdir = Path(tempfile.mkdtemp(prefix="teddy-porcelain-shapes-"))
    _build_repo(workdir)

    paths = [path for path, _ in CASES]
    inspector = SystemEnvironmentInspector()
    print(f"=== impl under test: {impl} ===")
    service = _context_service_class(impl)(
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
        context = service.get_context({"Session": paths}, include_tokens=False)
    finally:
        os.chdir(original_cwd)

    print("=== raw porcelain (repr per line, so quoting is visible) ===")
    for line in (porcelain or "").splitlines():
        print(f"  {line!r}")

    parsed = service._parse_git_status(porcelain)
    print("\n=== parsed map keys ===")
    for key, code in parsed.items():
        print(f"  {key!r} -> {code!r}")

    by_path = {item.path: item for item in context.items}
    print("\n=== join verdict per case ===")
    for path, description in CASES:
        item = by_path.get(path)
        observed = item.git_status if item else "<item missing>"
        marker = f"[{observed}]" if observed else "<none>"
        exact = path in parsed
        print(f"  {path!r}")
        print(f"    case      : {description}")
        print(f"    exact key : {exact}")
        print(f"    status    : {observed!r} -> {marker}")

    # A fixed implementation must mark every case; production is run only to
    # exhibit the defect, so its unmarked cases are evidence rather than failure.
    unmarked = [
        path for path, _ in CASES if not (by_path.get(path) and by_path[path].git_status)
    ]
    marked = len(CASES) - len(unmarked)
    print(f"\n=== verdict: {marked}/{len(CASES)} cases marked ===")
    if impl == "production":
        print(f"  unmarked (the defect): {unmarked}")
        return
    if unmarked:
        print(f"  FAILED, unmarked: {unmarked}")
        raise SystemExit(1)
    print("  PASSED, every case carries its marker")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "production")
