"""Probe: does the pre-prompt guard mirror the session-name derivation?

The guard must reject exactly the typed names that ``_determine_session_name``
hands to ``create_session`` verbatim, and nothing else. A guard keyed on
``name is not None`` additionally rejects an empty typed name, which today
falls through to the message-derived slug: a second behaviour change riding
alongside the ordering fix.
"""

from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(HERE))

from teddy_executor.adapters.inbound.session_cli_handlers import (  # noqa: E402
    _determine_session_name,
)
from teddy_executor.core.domain.models.exceptions import (  # noqa: E402
    InvalidSessionNameError,
)

from replica_session_name import validate_session_name  # noqa: E402

MESSAGE = "a perfectly ordinary goal"

CASES: list[tuple[str, str | None]] = [
    ("hostile typed name", "nibber/test"),
    ("empty typed name", ""),
    ("whitespace typed name", " "),
    ("verbatim typed name", "Auth 2.0 Rewrite"),
    ("traversal typed name", "../escape"),
    ("no typed name", None),
]


def _guard(name: str | None) -> None:
    """The pre-prompt check under test, mirroring the shipping fix."""
    if name:
        validate_session_name(name)


def _approximate_guard(name: str | None) -> None:
    """The rejected variant: guards on presence rather than on selection."""
    if name is not None:
        validate_session_name(name)


def _rejects(check, fragment: str) -> bool:
    try:
        check(fragment)
    except InvalidSessionNameError:
        return True
    return False


def main() -> int:
    print(f"message: {MESSAGE!r}")
    mismatches = 0
    for label, name in CASES:
        fragment = _determine_session_name(name, MESSAGE)
        # The typed name reaches create_session verbatim only when derivation
        # selects it; that selected fragment is what validation may reject.
        selected = fragment == name
        expected = selected and _rejects(validate_session_name, fragment)

        try:
            _guard(name)
            raised = False
            verdict = "accepts"
        except InvalidSessionNameError as error:
            raised = True
            verdict = str(error)

        try:
            _approximate_guard(name)
            approximate = False
        except InvalidSessionNameError:
            approximate = True

        ok = raised == expected
        mismatches += 0 if ok else 1
        print(f"--- {label}: name={name!r}")
        print(f"    derived fragment: {fragment!r}")
        print(f"    typed name becomes the fragment: {selected}")
        print(f"    guard rejects: {raised} (expected {expected})")
        print(f"    not-None guard rejects: {approximate}")
        print(f"    verdict: {verdict}")
        print(f"    {'ok' if ok else 'MISMATCH'}")

    print(f"mismatches: {mismatches}")
    return 0 if mismatches == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
