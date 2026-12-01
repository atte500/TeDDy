# Bug: Untracked Files Carry No Status Marker in the Reviewer Context Panel
- **Status:** Resolved
- **Milestone:** None (reported from an interactive session)
- **Vertical Slice:** None
- **Specs:** None

## Symptoms
Expected: every Context row whose file has a pending change states its code in brackets — `[M]` for a modified tracked file, `[U]` for an untracked one.
Actual: a row for a file git reports as untracked renders with no bracket at all, while modified tracked files render their marker. Reported by the operator from the TUI Context section.

## Context & Scope
### Regressing Delta
Not a regression. `02ec8385` ("feat(core): update ContextService to collect file metadata into ContextItem list") introduced both `_parse_git_status` and the item join, and its version carries the same `??` → `U` mapping with no path decoding and no directory awareness. Both halves of the defect have been present since the seam's first commit.

### Environmental Triggers
An interactive `teddy start` / `teddy resume` run (TUI plan reviewer) inside a git work tree that carries untracked files.

### Ruled Out
- Missing `??` mapping: both `ContextService._parse_git_status` and `format_context_item_label` already handle `??`/`U`, so the intent exists at both ends of the pipeline.

## Diagnostic Analysis
### Causal Model
Three links are verified by source reading so far:
1. `SystemEnvironmentInspector.get_git_status` runs `git status --porcelain -b` and returns its stdout verbatim.
2. `ContextService._parse_git_status` builds a `path -> code` map from that output, skipping the `##` branch header and rewriting `??` to `U`.
3. `format_context_item_label` emits ` [[<colour>]{code}[/]]`, which the markup parser renders as a bracketed, coloured code.

The marker therefore appears only when the porcelain path string and the `ContextItem.path` string are identical, because `_collect_items` joins them with `parsed_status.get(path, "")`.

The rendering half is verified clear: `format_context_item_label` emits `[[green]U[/]]`, the installed Textual `Tree` parses str labels with `rich.text.Text.from_markup` (`_tree.py:859`), and Rich renders that markup as the literal `[U]` (observed: `fresh.md [U] 0.1k`). A row that carries no marker was therefore never given a status code at all.

Two ways git's own output text diverges from a context path are observed against a real work tree (`02-porcelain-shapes-probe.py`):
1. A brand-new directory is reported only as its top-most entry — `?? freshdir/` for `freshdir/deep.md`, `?? a/` for `a/b/c/nested.md` — so no file beneath it ever owns a key.
2. Porcelain C-quotes any path carrying a space or a non-ASCII byte — ` M "with space.md"`, ` M "t\303\244dy.md"` — and `_parse_git_status` keys that quoted literal, so even a tracked, modified file joins against nothing.

The join therefore fails in two independent ways on three shapes of porcelain text: an exact key matches, a quoted key never matches, and a collapsed directory leaves no key at all.

### Discrepancies
- [x] Resolved: an untracked file whose parent directory is brand-new renders with no marker (observed `freshdir/deep.md` → `<none>`), while an untracked file in a tracked directory renders `[U]` (observed `fresh.md` → `[U]`). The exact-path join is the cause: no key exists for the file, either because porcelain collapsed its parent directory into one entry or because porcelain quoted the path.
- [x] Resolved: `git status --porcelain` (default `-unormal`) reports only the brand-new directory as `?? freshdir/`, so `_parse_git_status` keys that one entry by the directory and every file row beneath it joins against nothing, rendering with no marker.
- [x] Resolved: porcelain C-quotes a path carrying a space or a non-ASCII byte, and `_parse_git_status` keys the quoted literal (`'"with space.md"'`, `'"t\303\244dy.md"'`) instead of decoding it, so a tracked, modified file with such a name also renders no marker (observed: both → `<none>`, while `tracked.md`, `staged.md`, `removed.md` and `fresh.md` matched exactly and rendered `[M]`, `[A]`, `[D]`, `[U]`).
- [x] Resolved: the directory collapse is top-most only (`?? a/` for `a/b/c/nested.md`), so a correct join walks every ancestor directory rather than checking one level.

### Investigation History
1. Read the case-file template and traced the marker pipeline; observed `??` handled in both the parser and the formatter, which eliminated a missing mapping as the cause and moved the investigation to the path join.
2. Ran `spikes/debug/70-untracked-git-status-marker/01-untracked-status-mre.py`, which builds a real temp repo and drives the real `ContextService`. Observed porcelain emit ` M tracked.md`, `?? fresh.md`, `?? freshdir/`, and `_parse_git_status` produce `{'tracked.md': 'M', 'fresh.md': 'U', 'freshdir/': 'U'}`, which confirms the directory collapse but leaves `fresh.md`'s rendered label unobserved: the probe crashed in its own render step because it parsed the label with `textual.content.Content.from_markup`, which rejects `[[green]U[/]]` with `auto closing tag ('[/]') has nothing to close`.
3. Verified the rendering half inside the installed toolchain: `textual/widgets/_tree.py:859` parses a str label with `rich.text.Text.from_markup`, Rich renders `[[green]M[/]]` as `[M]` and `[[green]U[/]]` as `[U]`, while `textual.content.Content.from_markup` raises on both. The formatter and its bracket escaping are therefore correct, so the missing marker comes from an item that never received a code, and attention returns entirely to the path join.
4. Re-ran the corrected MRE (`01-untracked-status-mre.py`) with Rich as the renderer and a per-case marker verdict. Observed `tracked.md` → `[M]`, `fresh.md` → `[U]`, `freshdir/deep.md` → `<none>`, `keptdir/kept.md` → `<none>`, and every status shape (`''`, `' '`, `M`, `A`, `D`, `U`, `??`) rendering as expected through the formatter. This splits the behaviour by class: the marker is missing only for files beneath a brand-new directory, so the join — not the mapping, not the formatter — is the fault.
5. Extended the probe to every porcelain shape that can break the join (`02-porcelain-shapes-probe.py`, real work tree, real `ContextService`). Observed two independent divergences: the collapse is top-most only (`?? a/` covers `a/b/c/nested.md`), and porcelain C-quotes any path carrying a space or a non-ASCII byte (` M "with space.md"`, ` M "t\303\244dy.md"`), so `_parse_git_status` keys `'"with space.md"'` and `'"t\303\244dy.md"'` and both tracked, modified rows rendered `<none>`. The four paths whose text matched a key exactly rendered `[M]`, `[A]`, `[D]` and `[U]`. The join is therefore the single fault, failing on two shapes of porcelain text: quoted paths and collapsed directories.
6. Applied the two-half fix to the replica only (`replica_context_service.py`, staged byte-identical beforehand: `identical: True`, 25370 bytes) — decoding each porcelain path field into the path the workspace carries, and resolving a row's code by walking its ancestor directories when no exact key exists — then re-ran the probe with `replica`. Observed all eight cases carrying their marker: `freshdir/deep.md` → `[U]`, `a/b/c/nested.md` → `[U]`, `tädy.md` → `[M]`, `with space.md` → `[M]`, with the parsed key map showing the unquoted `'tädy.md'` and `'with space.md'`; `tracked.md`, `staged.md`, `removed.md` and `fresh.md` were unchanged. The fix is proven without touching production code.
7. Applied the replica's proven change verbatim to `src/teddy_executor/core/services/context_service.py`, then extended the parametrized badge suite with seven cases (a quoted path, a quoted non-ASCII path, a collapsed directory, a nested collapsed directory, a quoted rename destination, and the two over-correction boundaries). Observed the pre-existing parser suite green including its `R  old.py -> new.py` rename case, the extended file at 14 passed, `02-porcelain-shapes-probe.py production` reporting `8/8 cases marked` with `unmarked (the defect): []`, and the full suite green at `3145 passed, 5 skipped`. The defect is fixed in production, not only in the replica.

## Solution
### Root Cause
`ContextService._parse_git_status` keys git's porcelain output by its raw path field, and `_collect_items` joins a context row back to it by exact string equality. Two shapes of porcelain text carry a path that is not the path the workspace carries:
- A path holding a space or a non-ASCII byte is C-quoted and octal-escaped (`"with space.md"`, `"t\303\244dy.md"`), so the key is the quoted literal and no row ever matches it.
- A brand-new directory is reported as one trailing-slash entry (`?? freshdir/`, `?? a/`), so no file beneath it owns a key at all.

The second shape is the reported symptom; the first makes the defect broader than untracked files, silently hiding the badge for any modified, added, or deleted file whose name carries a space or a non-ASCII character. The join is the only faulty link: the `??` → `U` mapping, the status-to-colour map, and the `[[colour]CODE[/]]` label rendering are all correct, verified against the installed `rich`/`textual` toolchain.

The fix mutates neither the adapter's git command nor the payload's Git Status fence. `git status -uall` would emit one row per file inside an untracked tree and inflate the fence embedded into every turn's payload, and `-z` would put NUL separators into it. The join therefore decodes the quoted field and inherits the nearest reported ancestor directory.

The fix is applied directly in production, not merely proven in the replica: it was proven in the replica first, then moved into `src/` and re-verified there (parser suite 14 passed, production probe `8/8 cases marked`, full suite `3145 passed, 5 skipped`). Preserved artifacts: the MRE `spikes/debug/70-untracked-git-status-marker/01-untracked-status-mre.py`, the shape probe `spikes/debug/70-untracked-git-status-marker/02-porcelain-shapes-probe.py` (takes `production` or `replica`), and the sandbox replica `spikes/debug/70-untracked-git-status-marker/replica_context_service.py`. One limitation survives: a filename that is not valid UTF-8 still renders markerless, because `SystemEnvironmentInspector.get_git_status` decodes git's stdout with `errors="replace"` before the join sees it, and recovering it would require `-z` with raw byte decoding, which the payload fence forbids. Enforcement is the parametrized badge suite rather than a structural hook: a pattern-based checker cannot distinguish porcelain path text from any other line parsing, so the only checkable invariant would be the current shape of one function, which those cases already pin.

The fix grew a file that was already over the advisory 500-line cap: `context_service.py` measured 625 lines at its base `cb9bc6bf` and 739 at its tip `272b9512`, and the over-cap `src` membership was identical at both revisions, so the CI file-length step was red before and after this change rather than red because of it. That step sits in the non-blocking quality job — `continue-on-error: true` at `.github/workflows/ci.yml:61` — and the extraction this module needs is owned by [05-quality-gate-debt-reconciliation](/docs/project/milestones/05-quality-gate-debt-reconciliation.md), so the debt is recorded there with the measured figures instead of being folded into this fix.

### Affected Components
Applied within one production file and its matching test file; no shared port, signature, or data contract changed, so no migration path is required.
- `ContextService._parse_git_status`: decodes each porcelain path field before keying it, and selects a rename's destination outside quotes before decoding. Its keys stay internal — the only caller is `_collect_items`.
- `ContextService._collect_items`: resolves each row through the module-level `_resolve_status` instead of an exact-key read.
- `ContextService` module scope: the new `_decode_porcelain_path`, `_porcelain_destination`, and `_resolve_status` pure helpers with the porcelain constants they share.
- `SessionPruningService` (unchanged consumer): compares `item.git_status == "D"`. Decoding only widens when that comparison holds — a deleted file whose name carries a space now reaches `"D"` instead of `""` — which is the comparison's own intent, so it needs no change.
- `format_context_item_label` / `populate_context_detail` (unchanged): already map every code the join can produce. Their `"??"` arms are now unreachable defensive code, since the parser maps `??` to `U` before a badge reaches either surface; left in place as harmless and scheduled as cleanup debt under [06-01](/docs/project/slices/06-01-literal-helper-single-sourcing.md) in [06-cross-cutting-consolidation](/docs/project/milestones/06-cross-cutting-consolidation.md).
