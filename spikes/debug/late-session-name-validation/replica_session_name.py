"""Sandbox replica of the proposed public session-name validator.

Copied from ``SessionService._validate_session_fragment`` so the ordering fix
can be proven in a replica before any production file changes.
"""

from teddy_executor.core.domain.models.exceptions import InvalidSessionNameError

_FIRST_PRINTABLE_ASCII = 0x20
_DELETE_CONTROL = 0x7F
_PATH_HOSTILE_CHARS = frozenset('/\\<>:"|?*')


def _is_control_char(char: str) -> bool:
    """True for the ASCII controls and DEL, which cannot appear in a name."""
    return ord(char) < _FIRST_PRINTABLE_ASCII or ord(char) == _DELETE_CONTROL


def validate_session_name(fragment: str) -> str:
    """Return ``fragment`` unchanged when it is one portable path segment."""
    if not fragment.strip():
        raise InvalidSessionNameError(fragment, "must not be empty or whitespace-only")
    if ".." in fragment:
        raise InvalidSessionNameError(
            fragment, "must not contain a path traversal segment"
        )
    hostile = sorted({char for char in fragment if char in _PATH_HOSTILE_CHARS})
    if hostile:
        raise InvalidSessionNameError(fragment, f"must not contain {hostile[0]!r}")
    if any(_is_control_char(char) for char in fragment):
        raise InvalidSessionNameError(fragment, "must not contain control characters")
    if fragment.endswith((".", " ")):
        raise InvalidSessionNameError(fragment, "must not end with a dot or a space")
    return fragment
