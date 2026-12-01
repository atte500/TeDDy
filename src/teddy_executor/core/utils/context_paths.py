"""The context-manifest entry vocabulary and its one manifest rendering.

A manifest entry names a resource, or — when it leads with ``!`` — excludes the
path that follows it. Exclusion wins over any positive entry naming the same
path, because a manifest is evaluated as one union-minus-exclusions expression
and entry position carries no meaning across the three scopes that merge into
one roster.
"""

from typing import Iterable

from teddy_executor.core.utils.paths import normalize_resource_path

# The one reserved leading character: a path that begins with it cannot be
# written as a positive entry, the same limitation ``.teddyignore`` carries.
EXCLUSION_PREFIX = "!"


def is_exclusion(entry: str) -> bool:
    """True when an entry excludes the path it names rather than naming it."""
    return entry.startswith(EXCLUSION_PREFIX)


def exclusion_target(entry: str) -> str:
    """The normalized path an exclusion subtracts."""
    return normalize_resource_path(entry[len(EXCLUSION_PREFIX) :])


def render_context_entries(entries: Iterable[str]) -> str:
    """Render manifest entries one per line, positives sorted before exclusions.

    The payload format pins the roster as sorted and de-duplicated, so a rewrite
    keeps one entry per line with no repeats. Exclusions render after every
    positive entry because they subtract rather than name, and reading them last
    states the manifest as the expression it is.
    """
    ordered = list(dict.fromkeys(entries))
    positive = sorted(entry for entry in ordered if not is_exclusion(entry))
    excluded = sorted(entry for entry in ordered if is_exclusion(entry))
    return "\n".join(positive + excluded)
