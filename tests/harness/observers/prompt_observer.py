"""Fence-aware observer for a rendered Markdown Response Protocol prompt.

The shared prompt embeds Markdown examples inside fenced code blocks, so a
plain substring search would count fenced headings and action definitions as
live sections. This observer walks the rendered text while tracking fence
state and reports only the headings and action definitions the model sees
outside fences.
"""

from __future__ import annotations

import re
from typing import Dict, List, Set

from teddy_executor.core.domain.models.action_mode import ACTIONABLE_ACTION_NAMES

_FENCE_OPEN_RE = re.compile(r"^(`{3,}|~{3,})")
_H2_RE = re.compile(r"^##\s+(.+?)\s*$")
_H3_ACTION_RE = re.compile(r"^###\s+`([A-Z]+)`\s*$")


def _lines_outside_fences(rendered: str) -> List[str]:
    """Return the lines of ``rendered`` that sit outside fenced code blocks."""
    outside: List[str] = []
    fence_char = ""
    fence_len = 0
    for line in rendered.splitlines():
        stripped = line.strip()
        if not fence_char:
            match = _FENCE_OPEN_RE.match(stripped)
            if match:
                fence_char = match.group(1)[0]
                fence_len = len(match.group(1))
                continue
            outside.append(line)
            continue
        if stripped.startswith(fence_char * fence_len) and set(stripped) == {
            fence_char
        }:
            fence_char = ""
            fence_len = 0
    return outside


class PromptObserver:
    """Observer over a rendered MRP prompt for action-mode assertions."""

    def __init__(self, rendered: str) -> None:
        self._rendered = rendered
        self._outside_lines = _lines_outside_fences(rendered)

    def contains(self, text: str) -> bool:
        """True when ``text`` occurs anywhere in the rendered prompt."""
        return text in self._rendered

    def h2_headings(self) -> List[str]:
        """The rendered text of every unfenced H2 heading, in document order."""
        headings: List[str] = []
        for line in self._outside_lines:
            match = _H2_RE.match(line.strip())
            if match:
                headings.append(match.group(1))
        return headings

    def has_h2(self, name: str) -> bool:
        """True when an unfenced H2 heading renders with exactly ``name``."""
        return name in self.h2_headings()

    def action_definition_counts(self) -> Dict[str, int]:
        """Count unfenced action-definition headings per known action name."""
        counts: Dict[str, int] = {}
        for line in self._outside_lines:
            match = _H3_ACTION_RE.match(line.strip())
            if not match:
                continue
            name = match.group(1)
            if name not in ACTIONABLE_ACTION_NAMES:
                continue
            counts[name] = counts.get(name, 0) + 1
        return counts

    def action_definitions(self) -> Set[str]:
        """The set of known action names with an unfenced definition heading."""
        return set(self.action_definition_counts())
