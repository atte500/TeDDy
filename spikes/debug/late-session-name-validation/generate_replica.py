"""Generate the replica handler with the pre-prompt session-name validation.

Both anchors are asserted, so a drifted production source fails loudly instead
of silently producing a replica that proves nothing.
"""

from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SOURCE = ROOT / "src/teddy_executor/adapters/inbound/session_cli_handlers.py"
TARGET = HERE / "replica_session_cli_handlers.py"

IMPORT_ANCHOR = (
    "from teddy_executor.core.utils.string import canonical_agent_name, slugify\n"
)
IMPORT_ADDITION = "from replica_session_name import validate_session_name\n"

PROMPT_ANCHOR = (
    "        user_interactor: IUserInteractor = container.resolve(IUserInteractor)\n"
    "\n"
    "        # 2. Resolve message first if missing. Without a terminal nobody can\n"
)
PROMPT_REPLACEMENT = (
    "        user_interactor: IUserInteractor = container.resolve(IUserInteractor)\n"
    "\n"
    "        # A typed name that will become the fragment is rejected before the\n"
    "        # opening prompt consumes input. The guard mirrors the truthiness\n"
    "        # test in _determine_session_name, so an empty typed name still\n"
    "        # falls through to the message-derived slug exactly as it does today.\n"
    "        if name:\n"
    "            validate_session_name(name)\n"
    "\n"
    "        # 2. Resolve message first if missing. Without a terminal nobody can\n"
)


def _replace_once(text: str, anchor: str, replacement: str) -> str:
    count = text.count(anchor)
    if count != 1:
        raise SystemExit(f"anchor must occur exactly once, found {count}: {anchor!r}")
    return text.replace(anchor, replacement)


def main() -> None:
    source = SOURCE.read_text(encoding="utf-8")
    patched = _replace_once(source, IMPORT_ANCHOR, IMPORT_ANCHOR + IMPORT_ADDITION)
    patched = _replace_once(patched, PROMPT_ANCHOR, PROMPT_REPLACEMENT)
    TARGET.write_text(patched, encoding="utf-8")
    print(f"wrote {TARGET.relative_to(ROOT)} ({len(patched.splitlines())} lines)")


if __name__ == "__main__":
    main()
