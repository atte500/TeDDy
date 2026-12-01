"""Shared, pure path helpers for resource normalization and prompt selection.

Single-sources the path-normalization pipeline (Markdown-link target
extraction plus backslash -> slash conversion, exact ``./`` prefix stripping,
leading-slash stripping, and format-character scrubbing) so every consumer
delegates to one implementation and the behaviour cannot drift across modules.
Also hosts ``prefer_markdown``, the single source of the "a pre-authored
``.md`` prompt wins over a stale ``.xml`` with the same stem" rule shared by
every prompt resolver, and ``validate_session_segment``, the one rule deciding
whether a string can serve as a single portable path segment.
"""

import re
import unicodedata
from pathlib import Path
from typing import Iterable, Optional, TypeVar

from teddy_executor.core.domain.models.exceptions import InvalidSessionNameError

_LINK_PATTERN = re.compile(r"\[.*\]\((.*)\)")
_MARKDOWN_SUFFIX = ".md"
_T = TypeVar("_T", str, Path)

# The zero-width joiner and non-joiner are format characters, but they carry
# shaping semantics: they bind emoji sequences and control cursive joining in
# Arabic and Indic scripts, so a real file name can legitimately contain them.
_PRESERVED_FORMAT_CHARACTERS = frozenset("\u200c\u200d")


def strip_format_characters(value: str) -> str:
    """Remove format characters that occupy space but render as nothing.

    Zero-width spaces, byte-order marks, soft hyphens, and bidi controls survive
    every other normalization step. A path that carries one names a different
    file than the one it displays, so the removal happens before any other
    transformation. Shaping joiners stay because they change adjacent glyphs.
    """
    return "".join(
        char
        for char in value
        if char in _PRESERVED_FORMAT_CHARACTERS or unicodedata.category(char) != "Cf"
    )


def normalize_resource_path(resource_str: str) -> str:
    """Extracts the path from a Markdown link, or normalizes a raw path string.

    For a Markdown link ``[label](target)`` the ``target`` is extracted; any
    other input is treated as a raw path and stripped of surrounding whitespace.
    Both branches then normalize backslashes to forward slashes, strip an exact
    leading ``./`` (preserving leading dots such as ``.hidden``), and strip any
    leading ``/``. Invisible format characters are removed first, so a path
    never names a different file than the one it displays.
    """
    scrubbed = strip_format_characters(resource_str)
    match = _LINK_PATTERN.search(scrubbed)
    if match:
        normalized = match.group(1).replace("\\", "/")
        if normalized.startswith("./"):
            normalized = normalized.removeprefix("./")
        return normalized.lstrip("/")

    normalized = scrubbed.strip().replace("\\", "/")
    if normalized.startswith("./"):
        normalized = normalized.removeprefix("./")
    return normalized.lstrip("/")


def prefer_markdown(candidates: Iterable[_T]) -> Optional[_T]:
    """Returns the Markdown candidate when present, else the first candidate.

    Prompt files sharing a stem may coexist across extensions (e.g. a stale
    ``pathfinder.xml`` beside a new ``pathfinder.md``). Every prompt resolver
    routes its same-stem matches through this helper so a pre-authored Markdown
    prompt always wins regardless of directory listing order. Returns ``None``
    for an empty candidate iterable.
    """
    ordered = list(candidates)
    for candidate in ordered:
        if Path(candidate).suffix.casefold() == _MARKDOWN_SUFFIX:
            return candidate
    return ordered[0] if ordered else None


def match_prompt_stem(candidates: Iterable[_T], prompt_name: str) -> Optional[_T]:
    """Returns the candidate whose file stem names the given prompt.

    Every prompt resolver compares the stem casefolded, because a session writes
    its prompt files from the agent name it was given while the payload carrying
    that name may spell it differently. Resolution therefore has to select from
    the candidates actually present rather than from a guessed file name: a
    case-insensitive filesystem answers ``exists()`` for a wrong casing and
    hides the difference. The caller's type is preserved, so a resolver working
    on paths and one working on names share this one rule, and
    ``prefer_markdown`` settles a same-stem tie the way it does everywhere else.
    """
    wanted = prompt_name.casefold()
    matches = [
        candidate
        for candidate in candidates
        if Path(candidate).stem.casefold() == wanted
    ]
    return prefer_markdown(matches)


def session_root_from_turn_dir(turn_dir: str) -> str:
    """Returns the session root for a turn directory path.

    A turn lives at ``<session_root>/<turn>/``, so its session root is the turn
    directory's parent.
    """
    return str(Path(turn_dir).parent)


def session_root_from_plan_path(plan_path: str) -> str:
    """Returns the session root for a plan path inside a turn directory.

    A plan lives at ``<session_root>/<turn>/plan.md``, so its session root is two
    levels up. Delegating keeps one definition of the turn-to-session step.
    """
    return session_root_from_turn_dir(str(Path(plan_path).parent))


# ASCII control characters: everything below the space character, plus DEL.
_FIRST_PRINTABLE_ASCII = 0x20
_DELETE_CONTROL = 0x7F


def _is_control_char(char: str) -> bool:
    """True for the ASCII controls and DEL, which cannot appear in a name."""
    return ord(char) < _FIRST_PRINTABLE_ASCII or ord(char) == _DELETE_CONTROL


# Characters Windows forbids inside a single path segment; a fragment carrying
# any of them cannot become a portable session folder name.
_PATH_HOSTILE_CHARS = frozenset('/\\<>:"|?*')


def validate_session_segment(fragment: str) -> str:
    """Return ``fragment`` unchanged when it is one portable path segment.

    Raises ``InvalidSessionNameError`` when the fragment is empty, carries a
    traversal segment, contains a character Windows forbids in a name or a
    control character, or ends with a dot or a space — which Windows silently
    strips, so two sessions could collide on the stripped name. The rejection
    reason names the sorted-first hostile character, so the same fragment always
    reports the same reason.
    """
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
