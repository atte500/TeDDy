"""The context-manifest entry vocabulary, its manifest rendering, and its one
expansion pipeline.

A manifest entry names a resource, or — when it leads with ``!`` — excludes the
path that follows it. Exclusion wins over any positive entry naming the same
path, because a manifest is evaluated as one union-minus-exclusions expression
and entry position carries no meaning across the three scopes that merge into
one roster.
"""

import json
from dataclasses import dataclass
from typing import Collection, Iterable, Sequence

from teddy_executor.core.ports.outbound.file_system_manager import IFileSystemManager
from teddy_executor.core.utils.paths import normalize_resource_path

# The one reserved leading character: a path that begins with it cannot be
# written as a positive entry, the same limitation ``.teddyignore`` carries.
EXCLUSION_PREFIX = "!"

_URL_PREFIXES = ("http://", "https://")
_MANIFEST_SUFFIX = ".context"
_BARE_MANIFEST = "context"


def is_exclusion(entry: str) -> bool:
    """True when an entry excludes the path it names rather than naming it."""
    return entry.startswith(EXCLUSION_PREFIX)


def exclusion_target(entry: str) -> str:
    """The normalized path an exclusion subtracts."""
    return normalize_resource_path(entry[len(EXCLUSION_PREFIX) :])


def is_url(entry: str) -> bool:
    """True when an entry names a remote resource instead of a local path."""
    return entry.startswith(_URL_PREFIXES)


def is_manifest(entry: str) -> bool:
    """True when an entry names a ``.context`` file that expands into its entries."""
    return (
        entry.endswith(_MANIFEST_SUFFIX)
        or entry.endswith(f"/{_BARE_MANIFEST}")
        or entry == _BARE_MANIFEST
    )


def render_context_entries(entries: Iterable[str]) -> str:
    """Render manifest entries one per line, positives sorted before exclusions.

    The payload format pins the roster as sorted and de-duplicated, so a rewrite
    keeps one entry per line with no repeats. Exclusions render after every
    positive entry because they subtract rather than name, and reading them last
    states the manifest as the expression it is.
    """
    return "\n".join(_ordered_entries(entries))


def _ordered_entries(entries: Iterable[str]) -> list[str]:
    """The one entry order every manifest rewrite emits."""
    ordered = list(dict.fromkeys(entries))
    positive = sorted(entry for entry in ordered if not is_exclusion(entry))
    excluded = sorted(entry for entry in ordered if is_exclusion(entry))
    return positive + excluded


@dataclass(frozen=True)
class ContextExpansion:
    """What one entry set contributes and what it subtracts.

    ``included`` holds every path the positive entries expand into, and
    ``excluded`` holds the normalized paths every exclusion subtracts, so the
    roster is one subtraction over the union rather than a sequence of
    per-entry decisions.
    """

    included: frozenset[str]
    excluded: frozenset[str]


def expand_context_entries(
    entries: Sequence[str], file_system_manager: IFileSystemManager
) -> ContextExpansion:
    """Expand an entry set into the paths it contributes and the paths it subtracts.

    A manifest is a bundle of entries rather than a scope of its own, so an
    exclusion written inside a nested file subtracts from whatever roster the
    outer walk builds.
    """
    included, excluded = _expand(entries, file_system_manager, stack=())
    return ContextExpansion(frozenset(included), frozenset(excluded))


def resolve_context_entries(
    entries: Sequence[str], file_system_manager: IFileSystemManager
) -> list[str]:
    """The sorted roster an entry set states: its union minus its subtractions.

    Every positive entry expands first and the exclusions are removed once from
    the result, so entry order cannot change the outcome and a positive entry
    can never defeat an exclusion.
    """
    expansion = expand_context_entries(entries, file_system_manager)
    return sorted(_roster(expansion.included, expansion.excluded))


def _roster(included: Iterable[str], excluded: Collection[str]) -> list[str]:
    """The paths left once every exclusion is removed from the union.

    Comparison happens after normalization, so a Windows-form entry excludes the
    same path as its POSIX form.
    """
    return [path for path in included if normalize_resource_path(path) not in excluded]


def _expand(
    entries: Iterable[str],
    file_system_manager: IFileSystemManager,
    stack: tuple[str, ...],
) -> tuple[set[str], set[str]]:
    """Walk an entry set, accumulating contributions and normalized subtractions.

    ``stack`` names the manifests currently being expanded rather than every
    manifest ever seen: a self-referential entry terminates, while a manifest
    that is both included and excluded still expands on both sides.
    """
    included: set[str] = set()
    excluded: set[str] = set()

    for entry in entries:
        if is_exclusion(entry):
            target_included, target_excluded = _expand(
                [exclusion_target(entry)], file_system_manager, stack
            )
            excluded.update(
                normalize_resource_path(path)
                for path in _roster(target_included, target_excluded)
            )
        elif is_url(entry):
            included.add(entry)
        elif is_manifest(entry):
            if entry in stack:
                continue
            nested = file_system_manager.resolve_paths_from_files([entry])
            nested_included, nested_excluded = _expand(
                nested, file_system_manager, (*stack, entry)
            )
            included.update(nested_included)
            excluded.update(nested_excluded)
        elif file_system_manager.is_dir(entry):
            included.update(file_system_manager.list_directory_recursive(entry))
        else:
            included.add(entry)

    return included, excluded


@dataclass(frozen=True)
class ContextPruning:
    """What a pruning decision leaves behind, and whether anything moved."""

    entries: tuple[str, ...]
    changed: bool


def prune_context_entries(
    entries: Sequence[str],
    pruned_paths: Sequence[str],
    file_system_manager: IFileSystemManager,
) -> ContextPruning:
    """Apply the coverage rule for deselected paths to one manifest's entries.

    An explicit entry naming a deselected path is removed first, and an
    exclusion is then added if and only if a surviving entry would otherwise
    re-include that path. Coverage is measured over positive entries only, so an
    exclusion already present is never read as a reason a file stays out, and
    the three shapes of entry — file, directory, and manifest — follow one rule.
    """
    if not pruned_paths:
        return ContextPruning(tuple(entries), False)

    targets = {normalize_resource_path(path) for path in pruned_paths}
    surviving = [
        entry
        for entry in entries
        if is_exclusion(entry) or normalize_resource_path(entry) not in targets
    ]
    dropped = len(surviving) != len(entries)

    expansion = expand_context_entries(
        [entry for entry in surviving if not is_exclusion(entry)],
        file_system_manager,
    )
    recovered = {
        normalize_resource_path(included)
        for included in _roster(expansion.included, expansion.excluded)
    }
    already_excluded = {
        exclusion_target(entry) for entry in surviving if is_exclusion(entry)
    }

    additions = [
        f"{EXCLUSION_PREFIX}{target}"
        for target in sorted(targets)
        if target in recovered and target not in already_excluded
    ]

    if not dropped and not additions:
        return ContextPruning(tuple(entries), False)

    return ContextPruning(tuple(_ordered_entries(surviving + additions)), True)


def encode_pruned_context(paths: Sequence[str]) -> str:
    """Render a deselection as the JSON array the next turn decodes.

    A comma is a legal character in a path, so a comma-joined value corrupts any
    path holding one. The reviewed plan's metadata is never written back to
    ``plan.md``, so it never round-trips through the metadata list parser, which
    is what makes a JSON payload legal in a single-line metadata value.
    """
    return json.dumps(list(paths))


def decode_pruned_context(raw: str) -> list[str]:
    """Read the paths a reviewed plan deselected, or nothing when it pruned none.

    The value is asserted to be a JSON array of paths rather than split, because
    splitting on a comma is the corruption this transport exists to remove. A
    value that fails to parse is reported as the same contract failure, since
    both mean the producer did not write the array this decoder reads.
    """
    if not raw:
        return []

    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        parsed = None

    assert isinstance(parsed, list) and all(isinstance(path, str) for path in parsed), (
        "pruned_context must be a JSON array of paths"
    )
    return parsed
