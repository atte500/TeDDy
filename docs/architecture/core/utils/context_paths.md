# Component Design: Context Path Utilities
- **Status:** Implemented
- **Classification:** Core Utility
- **Source:** [`src/teddy_executor/core/utils/context_paths.py`](/src/teddy_executor/core/utils/context_paths.py)

## Purpose
Owns a context manifest as one expression: the entry vocabulary (a resource, or a `!`-prefixed exclusion), the manifest rendering that keeps every rewrite sorted and de-duplicated, the single expansion pipeline whose roster both payload assembly and pruning read, and the JSON encoding a reviewed plan's deselections travel in.

## Consumers
- [`ContextService`](../../core/services/context_service.md): Resolves every scope's entries into its roster and splits local paths from remote URLs, so an exclusion takes effect in the payload the reviewer and the model both see.
- [`SessionService`](../../core/services/session_service.md): Prunes the next turn's `turn.context` and the session's `session.context` through the coverage rule, and renders every manifest rewrite in the one entry order.
- [TextualPlanReviewer](../../adapters/inbound/textual_plan_reviewer.md): Encodes the paths a review deselected into `plan.metadata["pruned_context"]` on submit.
- [`SessionOrchestrator`](../../core/services/session_orchestrator.md): Encodes the programmatically harvested deselections into that same metadata key.
- [`SessionLifecycleManager`](../../core/services/session_lifecycle_manager.md): Decodes the value into the `pruned_paths` its transition forwards.

## Dependencies
- [`IFileSystemManager`](../ports/outbound/file_system_manager.md): Received as a call-time argument rather than constructor-injected, because every function here is pure over the manifest it is handed. Supplies `is_dir`, `list_directory_recursive`, and `resolve_paths_from_files`, so a directory and a nested manifest expand exactly as assembly expands them.
- [`normalize_resource_path`](./paths.md): Normalizes both sides of an exclusion comparison, so a Windows-form entry subtracts the same file as its POSIX form.

## Class Invariants
- `stateless_pure_functions`: Every function is a pure transformation of the entries and filesystem answers it is given; the module holds no state between calls.
- `exclusion_prefix_is_the_only_reserved_character`: A leading `!` turns an entry into an exclusion and nothing else is reserved, so a real path beginning with `!` cannot be written as a positive entry — the limitation `.teddyignore` already teaches.
- `subtraction_is_expansion_based`: An exclusion subtracts what the path it names expands into, computed through the same recursion that expands a positive entry. `!docs` therefore subtracts every file that directory contributes and never touches `docs-archive/x`, and `!nested.context` subtracts that manifest's whole contribution, so a file, a directory, a manifest, and a URL follow one rule.
- `one_union_minus_exclusions`: The roster is every positive expansion with the excluded expansions removed once, so entry order cannot change the outcome, a duplicate collapses, and a positive entry can never defeat an exclusion naming the same path. Re-inclusion is deleting the exclusion entry, never appending a positive entry beside it.
- `manifest_is_a_bundle_not_a_scope`: An exclusion read out of a nested `.context` merges into the same exclusion set the outer walk subtracts with, because a manifest contributes its entries rather than opening a scope of its own.
- `recursion_stack_not_a_visited_set`: `_expand` carries the manifests currently being expanded rather than every manifest ever seen, so a self-referential entry terminates while a manifest that is both included and excluded still expands on both sides.
- `coverage_measured_over_positive_entries`: `prune_context_entries` expands only the surviving positive entries, so an existing exclusion is never read as a coverage source and a path already excluded gains nothing.
- `exclusion_added_only_when_needed`: An explicit entry naming a deselected path is removed first, and one exclusion is then added if and only if a surviving entry would otherwise re-include it — which is why the three precedence cases collapse into one question.
- `no_compression`: The pruner writes one exclusion per deselected path and never a directory exclusion, because a directory exclusion is a standing entry that would also keep files added later out.
- `one_entry_order`: `_ordered_entries` is the only order any manifest rewrite emits — positives sorted among themselves, exclusions sorted among themselves and placed after every positive entry — so a rewrite cannot hoist an exclusion ahead of the entry it subtracts from, and an untouched manifest round-trips to the same bytes.
- `url_expands_to_itself`: A remote URL is never probed on disk and covers no local path, so an exclusion naming a URL subtracts exactly that URL.
- `unparseable_deselection_is_a_contract_failure`: `decode_pruned_context` asserts the value is a JSON array of strings rather than splitting it, so a producer reverting to the comma form fails loudly instead of corrupting a path that holds one.

## Inbound Ports
None — this module is an internal helper surface.

## Outbound Ports
None — the module declares no injected dependencies; the filesystem port arrives as an argument to the two functions that expand an entry set.

## Data Contracts
- **Manifest**: A newline-delimited entry set on disk (`turn.context`, `session.context`, `.teddy/init.context`), read verbatim with no entry expanded and no exclusion stripped at read time.
- **`ContextExpansion`**: A frozen dataclass carrying `included` and `excluded`, both `frozenset[str]` of normalized paths — what an entry set contributes and what it subtracts.
- **`ContextPruning`**: A frozen dataclass carrying `entries` (the already-ordered result) and `changed`, so a manifest that nothing moved stays byte-identical.
- **`EXCLUSION_PREFIX`**: The single reserved leading character, `!`.

## Operations

### `is_exclusion(entry) -> bool` and `exclusion_target(entry) -> str`
- **Preconditions:** `entry` is one manifest line.
- **Postconditions:** Report whether the entry excludes, and return the normalized path an exclusion subtracts.

### `is_url(entry) -> bool` and `is_manifest(entry) -> bool`
- **Preconditions:** `entry` is one manifest line.
- **Postconditions:** Report whether the entry is remote, and whether it names a `.context` file that expands into its entries. Both predicates live here because the pipeline needs them and `ContextService` renders links by the URL predicate, so a private copy elsewhere would be the cross-module duplication the architecture bans.

### `render_context_entries(entries) -> str`
- **Preconditions:** None.
- **Postconditions:** Returns one entry per line, de-duplicated, positives sorted among themselves with exclusions sorted after them.
- **Exceptions:** None.

### `expand_context_entries(entries, file_system_manager) -> ContextExpansion`
- **Preconditions:** None; a nonexistent entry is treated as a literal path rather than raising.
- **Postconditions:** Returns every path the positive entries contribute and every normalized path the exclusions subtract, walking nested manifests recursively under a stack that terminates a self-reference.
- **Exceptions:** None; a directory or manifest the filesystem refuses to expand contributes nothing.

### `resolve_context_entries(entries, file_system_manager) -> list[str]`
- **Preconditions:** None.
- **Postconditions:** Returns the sorted roster — the union of the positive expansions minus the excluded expansions, compared after normalization.
- **Exceptions:** None.

### `prune_context_entries(entries, pruned_paths, file_system_manager) -> ContextPruning`
- **Preconditions:** `pruned_paths` may be empty, in which case no filesystem call is made.
- **Postconditions:** Applies the coverage rule per deselected path: an explicit entry naming it is dropped, and one exclusion is added if and only if a surviving positive entry would otherwise re-include it. Coverage is measured over positive entries only, an existing exclusion for a path the pruner did not decide is preserved byte-identical, output is sorted and de-duplicated, and `changed` is true only when something moved.
- **Exceptions:** None; an unmatched path leaves the manifest unchanged because it is not an error.

### `encode_pruned_context(paths) -> str` and `decode_pruned_context(raw) -> list[str]`
- **Preconditions:** `raw` is the producer's `plan.metadata` value, absent or otherwise.
- **Postconditions:** Encode a deselection as a JSON array, because a comma is a legal path character; decode it back into paths, returning nothing for an absent value.
- **Exceptions:**
  - `AssertionError`: the value is not a JSON array of strings, named as `pruned_context must be a JSON array of paths`.
