# Slice: Context Pruning by Manifest Coverage
- **Status:** In Progress
- **Milestone:** None (ad-hoc slice)
- **Depends On:** None
- **Specs:** [context-payload-format](../specs/context-payload-format.md) — the exclusion grammar is a permanent manifest-format change.
- **Prototype:** None
- **Component Docs:** [SessionService](../../architecture/core/services/session_service.md), [ContextService](../../architecture/core/services/context_service.md), [Shared Path Utilities](../../architecture/core/utils/paths.md)
- **Scope Slug:** `context-pruning`

## Goal
Make a deselected context file actually leave the payload when the manifest entry that pulled it in names a directory or a nested manifest instead of that file, so the reviewer's Context panel honestly controls what the next turn receives, without rewriting a manifest entry the user wrote.

## Context
- `TextualPlanReviewer.action_submit` and `SessionOrchestrator._harvest_context` both stamp every `ContextItem` whose `selected` is `False` into `plan.metadata["pruned_context"]`, so both producers reach the same downstream path and neither needs new selection logic beyond the encoding below.
- `SessionLifecycleManager` splits that metadata string and forwards the result as `pruned_paths` into `SessionService.transition_to_next_turn`.
- `SessionService._prune_context_paths` subtracts each pruned path from the entry sets `SessionRepository.read_context_file` returns for the current turn's `turn.context` and the session's `session.context`, using a literal membership test against each entry.
- `read_context_file` returns manifest entries verbatim: it drops empty lines, strips whitespace, and filters through `is_valid_path`, but never expands an entry. An entry naming a directory is therefore never a member of the set the pruner subtracts from.
- `ContextService._resolve_files_to_paths` performs the expansion the reviewer displayed: `_resolve_recursive` branches on URL, then `.context` manifest (via `IFileSystemManager.resolve_paths_from_files`, recursing into each resolved entry), then `is_dir` (via `list_directory_recursive`), then a literal append. Its output is the root-relative POSIX list the payload embeds and the reviewer shows.
- The defect follows: a `session.context` holding `docs/` plus a reviewer deselecting `docs/a.md` writes a pruning instruction that cannot match, so the directory entry survives and re-expands into `docs/a.md` on every later turn.
- `IFileSystemManager` already declares `is_dir`, `list_directory_recursive`, and `resolve_paths_from_files`, and `SessionService` already holds that port, so coverage is computable with no new port and no constructor change.
- **Grammar (product decision, 2026-12-01):** the manifest gains exactly one construct: an entry whose first character is `!` excludes the path that follows it. Every other entry keeps today's meaning, so `!` is the only reserved leading character. It is the vocabulary `.teddyignore` already teaches, and it needs no read-side change: `is_valid_path` rejects only an empty string, a `#` comment, a `**` glob, a colon outside `http:`/`https:`, and the Markdown markers `- **`, `* **`, and `Command:`, while the nested reader skips only `#` lines and lines carrying `*?"<>|`.
- **Pruning is a coverage decision, not a text decision.** Three cases are the whole rule, and they answer both precedence questions:
  - *covered but never named*: the covering entry is left byte-identical and one exclusion entry is added, because the covering entry must keep its meaning and files added beneath it later must keep appearing;
  - *named and nothing else covers it*: the explicit entry is dropped and no exclusion is written, because an exclusion nothing needs is noise, and a manifest must not keep an entry stating the opposite of the decision;
  - *named and also covered*: the explicit entry is dropped **and** one exclusion entry is added in the same write, because dropping only the entry would let the covering entry resurrect the file.
- So an explicit entry is always removed before an exclusion is ever added, and an exclusion is added if and only if a surviving entry would otherwise re-include the file. Re-pruning the same path changes nothing, and two pruned paths never produce two identical entries.
- A minimal removal stays minimal: when an explicitly named file loses its only entry, no exclusion is recorded, so a directory covering it added later correctly brings the file back. The manifest records what was decided, not what might be decided later.
- **An exclusion subtracts the expansion of the entry it names, computed by the same pipeline that built the roster.** `!docs/a.md` subtracts one file, `!docs` subtracts every file that directory contributes, and `!docs/nested.context` subtracts that manifest's whole contribution. So the three shapes of entry — file, directory, and manifest — follow one rule, and a directory exclusion works because a directory entry is itself an expansion. Prefix matching against resolved paths is deliberately rejected: `!docs` must not touch `docs-archive/x`, and a string prefix can never express a manifest's contribution.
- **Never compress per-file exclusions into a directory exclusion.** A directory exclusion is a standing entry that also keeps files added later out, so deselecting every file under `docs/` writes one exclusion per file and leaves the directory entry live. Compressing them into `!docs/` would silently reintroduce the live-directory freeze that disqualified the explicit-expansion shape, which is the same defect wearing the new syntax. The reviewer therefore emits only per-file exclusions; `!docs` and `!docs/nested.context` are hand-written capabilities of the format.
- **Resolution subtracts once from the union, never per entry:** every positive entry is expanded first and the excluded expansions are removed once from the result. Entry order therefore cannot matter, and an exclusion can never be defeated by the entry it contradicts. The manifest is a set expression evaluated in one pass: a duplicated entry collapses to one, an entry whose path its own expansion already produced adds nothing, and an exclusion placed before or after a positive entry subtracts identically. Re-including an excluded path is done by deleting its exclusion entry, never by appending a positive entry beside it, because only position could distinguish the two and position carries no meaning here. The expressiveness cost is one-directional and is stated rather than implied: because a positive entry never outranks an exclusion, keeping a directory while dropping one file is the two-entry form `docs/` beside `!docs/a.md` and works, which is exactly what the panel emits, while excluding a directory while putting one file back cannot be written as `!docs` beside `docs/a.md`, because that positive entry would be inert. The second shape is written as one exclusion per excluded sibling instead, and that asymmetry is why the format exposes directory exclusions to a human while the panel never emits one itself. An exclusion is expanded through the same recursion, so an excluded `.context` contributes its contents and an excluded URL contributes itself.
- **Coverage is measured over positive entries only.** An exclusion is a subtraction and never a coverage source, so the pruner expands the positive entries, subtracts the exclusions already present, and only then applies the three-case rule to the paths it was asked to prune. A manifest that already holds exclusions therefore gains a new exclusion beside them and never an exclusion of an exclusion, and an exclusion for a path the pruner did not decide is written back byte-identical.
- Excluded entries are compared after `normalize_resource_path`, so a Windows-form entry excludes the same file as its POSIX form. An exclusion matching nothing is inert and left in place rather than guessed at.
- Exclusions subtract from the whole resolved roster wherever they appear in the manifest tree: a `.context` file is a bundle of entries, not a scope of its own, so an exclusion inside a nested manifest affects the turn's roster too.
- Nothing records a manifest entry's provenance, so an entry seeded from `init.context`, passed via `-c`, written by an execution effect, and hand-edited are indistinguishable. Every rule above treats them identically, and an entry no rule touches is written back exactly as it was written.
- The reviewer's panel is built from the resolved roster, so an excluded file stops appearing once the session manifest excludes it. Re-inclusion is a manifest edit, which `e` on the Session label already opens (delivered by [04-06](./04-06-context-actions.md)); the panel gains no re-select action here.
- `docs/project/specs/context-payload-format.md` pins the roster as sorted and de-duplicated, so the write-back keeps one entry per line: positive entries sorted among themselves, exclusion entries sorted among themselves and placed after every positive entry.
- `docs/architecture/core/utils/paths.md` declares no injected dependencies by contract, so the shared expansion pipeline needs its own stateless module rather than a graft onto the path utilities.
- **Encoding, folded in from the review:** `pruned_context` is a comma-joined string today, so any path containing a comma corrupts it for plain-file pruning as well. A reviewed plan is never written back to `plan.md`, so the metadata value never round-trips through `parse_plan_metadata` and can carry any single-line payload; it becomes a JSON array encoded by both producers and decoded by the one consumer.
- **Resolved in review, recorded so it is not re-opened:** auto-pruning never deselects a Session-scope item, because every heuristic gates on `scope == "Turn"`; auto-pruned Turn-scope paths do reach `pruned_context` and persist as `turn.context` removals, which is the working-set delta the transition's ordering comment intends because a later `READ` re-adds the file.

## Scenarios

> As a developer reviewing a plan, I want deselecting one file that a directory entry pulled in to keep that file out of every later turn, so that the Context panel controls the payload it claims to control.

```gherkin
Given a session whose session.context holds the directory entry docs/
And the reviewer shows that directory's files
When the user deselects docs/a.md and submits the reviewed plan
Then the next turn's session.context still holds the byte-identical entry docs/
And it gains the single exclusion entry !docs/a.md after it
And the next turn's payload embeds docs/b.md and not docs/a.md
And a further turn keeps docs/a.md out with no user action
```

> As a developer, I want an explicit entry that contradicts my decision removed rather than shadowed, so the manifest never states two opposite things.

```gherkin
Given a session whose session.context holds the explicit entry docs/a.md and no directory entry
When the user deselects docs/a.md and submits the reviewed plan
Then the next turn's session.context names neither docs/a.md nor !docs/a.md
And the next turn's payload does not embed docs/a.md
```

> As a developer whose manifest names a file twice, once explicitly and once through its directory, I want deselection to win anyway.

```gherkin
Given a session whose session.context holds the directory entry docs/ and the explicit entry docs/a.md
When the user deselects docs/a.md and submits the reviewed plan
Then the next turn's session.context no longer holds the explicit entry docs/a.md
And it holds !docs/a.md beside the untouched directory entry docs/
And the next turn's payload embeds docs/b.md and not docs/a.md
```

> As a developer, I want to strike out a whole directory at once, including everything it expands to.

```gherkin
Given a session whose session.context holds the directory entry docs/ and the manifest entry docs/nested.context
When the user adds the entries !docs/ and !docs/nested.context by hand
Then the next turn's payload embeds no file under docs/ and none of the nested manifest's contribution
And the positive entries docs/ and docs/nested.context are left byte-identical
And a file added to docs/ afterwards stays out, because the exclusion is a standing entry
```

> Guard against over-fixing: an untouched directory entry must stay live and stay verbatim.

```gherkin
Given a session whose session.context holds the directory entry docs/
And the reviewer deselects nothing inside docs/
When the user submits the reviewed plan
Then session.context still holds the directory entry docs/
And no exclusion entry is written
And a file added to docs/ afterwards appears in the next turn's payload
```

## Edge Cases
- **Covered, never named**: If a directory or nested-manifest entry covers the pruned path without naming it, then the entry is left byte-identical and one exclusion is added, because the entry's meaning must survive and files added beneath it later must keep appearing.
- **Named, nothing else covers it**: If the pruned path is an explicit entry and nothing else covers it, then the entry is dropped and no exclusion is written, because an exclusion nothing needs is noise and a manifest must not keep an entry stating the opposite of the decision.
- **Named and also covered**: If the pruned path is an explicit entry and a directory or nested-manifest entry also covers it, then the entry is dropped and one exclusion is written, because dropping only the entry would let the covering entry resurrect the file.
- **Repeated coverage**: If two positive entries both cover the pruned path, then one exclusion excludes it, because subtraction happens once against the union rather than per entry.
- **Repeated decision**: If an exclusion for the pruned path is already present, then nothing is appended and the existing entry is preserved byte-identical, because a second identical entry is noise and the pruner has no cause to rewrite a line it did not decide.
- **Repeated positive entry**: If a path is named twice, or named explicitly and also pulled in by a covering entry, then it resolves once, because the manifest is a set and a duplicate states nothing new.
- **Order irrelevance**: If an exclusion sits before the positive entry it subtracts, then the result is identical to sitting after it, because the manifest is evaluated as one union-minus-exclusions expression rather than as a sequence of decisions.
- **Contradictory pair**: If a positive entry and an exclusion name or cover the same path, then the exclusion wins from either position and the positive entry stays inert, because position carries no meaning across three merged scopes and the pruner must never delete an entry it was not asked about.
- **Re-inclusion**: If an excluded path should come back, then its exclusion entry is deleted, because appending a positive entry would require position to decide the outcome.
- **Self-referential exclusion**: If an exclusion names the manifest that contains it, then it contributes nothing and the walk terminates, because the manifest guard applies to exclusions exactly as it does to positive entries.
- **Directory minus one file**: If a user wants a whole directory except one file, then it is written as the positive directory entry plus one exclusion of that file, because a positive entry and an exclusion compose in that direction and it is exactly what the panel emits when one file beneath a live directory is deselected.
- **Reinstating a file under an excluded directory**: If a user wants an excluded directory with one file put back, then it is written as one exclusion per excluded sibling rather than as an exclusion plus a positive entry, because a positive entry never outranks an exclusion and that two-entry form would need position to decide.
- **Re-covering after a minimal removal**: If an explicitly named file lost its only entry and a directory covering it is added later, then the file reappears, because the later entry is a newer decision and no exclusion was recorded to contradict it.
- **Directory exclusion**: If an exclusion names a directory, then that directory is expanded through the same pipeline as a positive entry and its whole expansion is subtracted, because a directory entry is itself an expansion and one rule must cover both.
- **Manifest exclusion**: If an exclusion names a `.context` manifest, then that manifest's whole contribution is subtracted, because an entry's expansion is the only honest statement of what it covers.
- **Sibling prefix**: If an exclusion names docs, then docs-archive/x is untouched, because an exclusion names a path entry and never a string prefix.
- **No compression**: If every file under a directory is deselected, then one exclusion per file is written and no directory exclusion appears, because a directory exclusion also keeps future files out and would freeze a directory the user left live.
- **Nested manifest exclusion**: If an exclusion appears inside a nested `.context` file, then it subtracts from the whole roster, because a manifest is a bundle of entries and not a scope.
- **Nested manifest coverage pruned**: If the decision names a path contributed by a nested manifest, then the outer manifest gains the exclusion and the nested file keeps its content untouched, because it can be a tracked user artifact and rewriting it would falsify a file the user owns.
- **Stale exclusion**: If an exclusion names a path that no longer exists, then it is inert and left in place, because the pruner must not guess whether the user meant to keep it.
- **Excluded file in the panel**: If a path is excluded, then the reviewer does not list it, because the panel is built from the resolved roster and the payload genuinely does not carry it; re-inclusion is a manifest edit.
- **Leading bang in a filename**: If a real path begins with `!`, then it cannot be expressed as a positive entry, because the prefix is reserved — the same limitation `.teddyignore` carries.
- **Separator form**: If a pruned path and a manifest entry differ only in separator style, then they compare equal through `normalize_resource_path`, because Windows-form paths reach the same comparison.
- **Uncovered path**: If no entry covers a pruned path, then the manifest is left unchanged, because an unmatched path is not an error.
- **Empty pruned set**: If `pruned_paths` is empty, then neither manifest is expanded and both stay byte-identical, because a plan that pruned nothing must pay nothing and change nothing.
- **Nonexistent entry**: If an entry names a path that does not exist, then it is treated as a literal path and never expanded, because the pruner must not raise where `ContextService` does not.
- **URL entry**: If an entry is a remote URL, then it is never rewritten, and an exclusion naming a URL subtracts exactly that URL, because a URL expands to itself and covers no local path.
- **Idempotence**: If the same pruned paths are applied twice, then the second application leaves the manifest unchanged, because the first already expressed the decision.
- **Sorted output**: If a manifest is rewritten, then it stays one entry per line and de-duplicated, with positive entries sorted among themselves and exclusion entries sorted among themselves after them, because the payload format pins a sorted roster.
- **Comma in a path**: If a pruned path contains a comma, then it survives the transport intact, because the metadata value is a JSON array rather than a comma-joined string.

## Key Unknowns
- None. The exclusion grammar and its precedence were settled by two product decisions on 2026-12-01 — the grammar itself, and the three-case coverage rule. The remaining mechanical questions were verified against source rather than assumed: both readers admit a bang-prefixed entry, so no predicate changes; a directory's expansion contains neither its own entry nor a nested manifest's contribution, which is why an exclusion is expanded through the same pipeline instead of prefix-matched; and `IFileSystemManager` already exposes every operation the coverage rule needs. The Developer therefore receives no open `[Domain]`, `[Technical]`, `[Functional]`, or `[Harness]` question.

## Impact
1. `[NEW]` `core/utils/context_paths.py` — the single expansion pipeline. `expand_context_entries(entries, file_system_manager)` maps every entry to the paths it contributes, and `resolve_context_entries(entries, file_system_manager)` returns the sorted roster: the union of the positive expansions minus the expansions of every excluded entry, each exclusion expanded through that same function so a file, a directory, and a manifest are subtracted by one rule. Both `ContextService` and `SessionService` call it, so the pruner measures coverage exactly as assembly includes it.
2. `[EXTEND]` `SessionService._prune_context_paths` — becomes coverage-aware, applying the three-case rule to `turn.context` and `session.context` through one shared function, gating every expansion on a non-empty pruned list, and never emitting a directory exclusion on the user's behalf.
3. `[MIGRATE]` `ContextService._resolve_scoped_paths` — delegates to `resolve_context_entries`, so exclusions take effect in the payload the reviewer and the model both see.
4. `[PRUNE]` `ContextService`'s private expansion helpers — removed once the shared module owns them, keeping only the predicates its payload assembly still uses elsewhere.
5. `[MIGRATE]` The `pruned_context` transport — both producers (`TextualPlanReviewer.action_submit`, `SessionOrchestrator._harvest_context`) encode a JSON array and the one consumer (`SessionLifecycleManager`) decodes it, so a comma in a path stops corrupting the list.
6. `[MIGRATE]` The manifest-format spec — `docs/project/specs/context-payload-format.md` gains the exclusion construct, its expansion-subtraction rule, the three-case precedence, the no-compression rule, and the `!` reservation, because that format is a permanent contract.
7. `[MIGRATE]` Component pages — `session_service.md` states the coverage rule as a class invariant, `context_service.md` states that resolution is delegated, and a new `core/utils/context_paths.md` documents the pipeline, with `ARCHITECTURE.md` gaining the Component Map row and a `Context Exclusion` entry under Ubiquitous Language.

Surfaces producing the deselection metadata: both producers are covered by the pruner change plus the shared encoding change; neither gains selection logic. Manifests rewritten: `turn.context` and `session.context` only. Explicitly excluded: archived turn manifests, nested `.context` files, and `.teddy/init.context`.

## Deliverables
- [x] **Wiring** — Add `tests/suites/integration/core/services/test_context_pruning_coverage_integration.py`: over a real temporary workspace with the real adapters, seed a session whose `session.context` names a directory, drive `transition_to_next_turn` with one expanded file as a pruned path, and assert the next `session.context` keeps the directory entry byte-identical, gains exactly one exclusion entry, and that `IGetContextUseCase.get_context` over that manifest embeds the sibling and not the pruned file. Written before the Core change and landed with the commit that turns it green.
- [x] **Refactor** — Move the expansion pipeline into `core/utils/context_paths.py` and teach it the exclusion construct: an entry leading with `!` is expanded through the same recursion as a positive entry and its expansion is subtracted once from the union, so files, directories, and manifests follow one rule. Have `ContextService._resolve_scoped_paths` delegate to it and delete the now-unreferenced private helpers. No read-side change is needed, since both readers already pass a bang-prefixed entry through. Thread the manifest guard through exclusions so a self-referential entry terminates instead of recursing. Add the exclusion resolution cases to `tests/suites/unit/core/services/test_context_recursion.py`, covering file, directory, manifest, sibling-prefix safety, order irrelevance, duplicate collapse, and a self-referential exclusion.
- [ ] **Core** — Make `SessionService._prune_context_paths` apply the three-case coverage rule to both manifests through one shared function that measures coverage over positive entries only, gated on a non-empty pruned list, writing sorted and de-duplicated output with exclusions placed after the positive entries and never compressing per-file exclusions into a directory exclusion. Add the unit regressions driven by the Edge Cases to `tests/suites/unit/core/services/test_session_service_pruning.py`, beside the existing fixtures, covering covered-never-named, named-alone, named-and-also-covered, repeated decision, an existing exclusion preserved untouched while a sibling beneath the same directory is pruned, nested-manifest coverage, no-compression, and an untouched manifest staying byte-identical.
- [ ] **Core** — Replace the comma-joined `pruned_context` transport with a JSON array across both producers and the consumer, move the affected assertions in `test_session_orchestrator_pruning.py`, `test_session_primary_path_pruning.py`, the lifecycle tests, and the reviewer tests to the encoded form, and add one regression where a pruned path contains a comma.
- [ ] **Cleanup** — Add `docs/architecture/core/utils/context_paths.md`, the Component Map row and `Context Exclusion` Ubiquitous Language entry in `docs/architecture/ARCHITECTURE.md`, the coverage invariant on `session_service.md`, the delegation note on `context_service.md`, and the exclusion grammar, the three-case precedence, the no-compression rule, and the set semantics (order irrelevance, duplicate collapse, exclusion precedence over a contradictory positive entry, and the route to re-inclusion) in `docs/project/specs/context-payload-format.md`.

## Implementation Notes
- The exclusion grammar, its precedence, and the no-compression rule are the three product decisions this slice needed; all were settled on 2026-12-01, so the Developer receives no open `[Domain]`, `[Technical]`, `[Functional]`, or `[Harness]` question.
- Red-Green-Refactor order: the integration journey is written first, the extract-and-teach-exclusions refactor lands green on its own, and the Core change turns the journey green.
- One shared function takes `(entries, pruned_paths, file_system_manager)` and returns the rewritten entry list plus whether it changed, so the two manifests cannot acquire two behaviours.
- Additive safety is why the grammar is a prefix rather than an entry rewrite: an unupdated reader treats an exclusion entry as a literal path, so the payload shows one nonexistent resource entry and no entry the user wrote is destroyed, where rewriting a covering entry into an explicit expansion would erase a hand-written directory entry and stop picking up files added later.
- Encoding safety: a reviewed plan never round-trips through `parse_plan_metadata`, so JSON is legal in a metadata value even though the metadata list parser splits on the first colon.
- Order-independence is forced rather than chosen: the payload is the union of `session.context`, `turn.context`, and every nested manifest's entries, so an order-dependent rule would need a total order across files no user can observe, and the same pair of entries could resolve one way in a session turn and another way inside a hand-edited nested file. Exclusion-wins is the only composition that yields the same roster however the scopes are concatenated, which is why re-inclusion is a manifest edit rather than a second entry.
- No structural hook is added. Comparing coverage rather than entry text, and refusing to compress, are semantic properties of one function and state themselves in the component page rather than masquerading as lexical patterns a linter could catch.

### Deliverable 1 — Wiring (landed)
- The journey is `tests/suites/integration/core/services/test_context_pruning_coverage_integration.py`: a real workspace with `docs/a.md` beside `docs/b.md`, a `session.context` holding only `docs/`, and one real `ISessionManager.transition_to_next_turn` call carrying `pruned_paths=["docs/a.md"]`. Its Red failed on exactly one line — `assert ['docs/'] == ['docs/', '!docs/a.md']` — which attributed the defect to the literal membership test rather than to a harness mismatch, and nothing else.
- `core/utils/context_paths.py` was introduced one deliverable early, because the `!` prefix is a grammar character shared by two services and the architecture forbids duplicating a magic literal across modules. It holds `EXCLUSION_PREFIX`, `is_exclusion`, `exclusion_target`, and `render_context_entries`; the Refactor deliverable adds the expansion pipeline to this same module rather than replacing it.
- `render_context_entries` renders one entry per line, de-duplicated, with positives sorted among themselves and exclusions sorted after them, so a rewrite can never place an exclusion ahead of the entries it subtracts from and an untouched manifest still round-trips to the same bytes.
- Three mechanics are deliberately crude and each is owned by a named later deliverable: subtraction here is literal rather than expansion-based (Refactor expands a file, a directory, and a manifest through one recursion); only `session.context` records the decision, and coverage is not measured over positive entries (Core pruner applies the three-case rule to both manifests); and the transport is still comma-joined (Core replaces it with a JSON array).
- Both crude forms are inert for every pre-existing caller: no manifest in the suite previously carried a `!`-prefixed entry, which is why the change is additive rather than breaking, and the full suite confirmed it at `3154 passed, 5 skipped`.

### Deliverable 2 — Refactor (landed)
- `core/utils/context_paths.py` now owns the whole pipeline beside the vocabulary it already held: `expand_context_entries` returns a frozen `ContextExpansion` of `included` and `excluded` frozensets, `resolve_context_entries` returns the sorted roster, and `_roster` / `_expand` are the private halves. `is_url` and `is_manifest` moved in as well, because the pipeline needs both and `ContextService` renders links by the URL predicate, so leaving a private copy behind would be the cross-module duplication the architecture bans.
- `_expand` carries a recursion *stack* rather than a global visited set, and that choice is forced by two Edge Cases rather than chosen: an exclusion inside a nested manifest must subtract from the whole roster, and an exclusion naming a manifest must subtract that manifest's contribution. One visited set shared across both sides would expand `docs/nested.context` for the positive entry and then skip it for `!docs/nested.context`, silently dropping the subtraction. The stack terminates a self-referential entry while still letting the same manifest expand on both sides.
- The manifest arm merges both accumulators, so an exclusion read out of a nested file lands in the same `excluded` set the outer walk subtracts with — a manifest is a bundle of entries, not a scope. `_roster` normalizes both sides of the comparison, which is what makes a Windows-form entry exclude the same file as its POSIX form.
- `ContextService._resolve_scoped_paths` delegates both arms (the no-`context_files` default and every named scope), and six members were deleted in one span: `_resolve_files_to_paths`, `_resolve_recursive`, `_expand_manifest`, `_expand_directory`, `_is_manifest`, and `_is_url`. `is_url` is imported at the two call sites that remain — the local/remote split in `get_context` and the link renderer in `_format_file_section`.
- The roster suite is `test_context_recursion.py`, migrated off the two private helpers it used to drive: directory expansion, URL non-probing, a literal nonexistent entry, file/directory/manifest/URL exclusion, sibling-prefix safety (`docs` never touching `docs-archive`), order irrelevance, duplicate collapse, the Windows separator form, an exclusion inside a nested manifest, a self-referential exclusion, and the alphabetical roster. `Container` and `WebContentService` are no longer constructed merely to reach a stateless function.
- One Local Flaw surfaced and was migrated rather than worked around: `test_get_context_distinguishes_between_manifests_and_targets` pinned `["file_a.py", "README.md"]`, the manifest's declaration order, under a comment stating "Order depends on input order". The payload spec pins the roster as alphabetical, so the expectation became `["README.md", "file_a.py"]` and the comment states the new rule. `test_the_roster_reads_alphabetically_whatever_the_entry_order` pins the sort on its own terms, so dropping the `sorted()` call fails a unit test instead of quietly reordering every payload.
- No Edge Case contradicted the code. The boundary hook confirms the shape the slice assumed: `core/utils/` may import a core port, and the pipeline imports no adapter and no DI framework. Full suite: `3166 passed, 5 skipped`.

## Verification
1. **Seed a directory entry and start a session:** write `README.md` and `docs/project` into `.teddy/init.context`, then run `teddy start -m "review the context panel"`.
2. **Deselect one expanded file:** in the reviewer, open the Context section, deselect one file under `docs/project/`, and submit using the reviewer's submit binding.
3. **Inspect the session manifest:** read `.teddy/sessions/<session>/session.context` and verify the `docs/project` entry is byte-identical, exactly one `!docs/project/<file>` entry was appended at the end, and no unrelated entry moved.
4. **Confirm the payload honours it:** run `teddy resume -m "continue"`, open the new turn's `input.md`, and verify the deselected file is absent from `## Resource Contents` while a sibling under the same directory is embedded.
5. **Negative check — untouched directories stay live:** submit a review that deselects nothing, grep for the exact `docs/project` entry, and verify it is present with no exclusion beside it.
6. **Double-coverage check:** add an explicit `docs/project/PROJECT.md` entry beside `docs/project`, deselect that file, then verify the explicit entry is gone while `!docs/project/PROJECT.md` sits beside the untouched directory entry.
7. **Explicit-only check:** with only an explicit file entry and no directory entry, deselect that file and verify the entry disappears with no exclusion left behind.
8. **Whole-directory check:** deselect every file under `docs/project/` and verify the manifest gains one exclusion per file and no `!docs/project`, then confirm a newly added file under that directory still appears in the next payload.
9. **Hand-written directory exclusion:** add `!docs/project` beside `docs/project`, resume, and verify no file under that directory reaches `## Resource Contents`, that `docs/project/PROJECT.md` itself is excluded too, and that `docs/project-archive` files are untouched.
10. **Comma check:** deselect a file whose name contains a comma and verify the next manifest excludes it, proving the encoded transport carried the path intact.
11. **Order and multiplicity check:** hand-write the exclusion twice, once before and once after the `docs/project` entry, then resume in each arrangement and verify `## Resource Contents` is identical both times; the duplicate collapses on read because the manifest is parsed as a set, and the next write triggered by an actual deselection emits it once.
12. **Contradiction check:** hand-write an explicit positive entry beside an exclusion of that same path, resume, and verify the file is absent while the positive entry is still present, proving the exclusion wins without the pruner deleting a line it was not asked about.
13. **Existing-exclusion round trip:** hand-write `docs/project` beside `!docs/project/PROJECT.md`, then deselect a second file under `docs/project/` in the reviewer and verify the manifest gains only that file's exclusion, leaves the existing one byte-identical, and contains no doubled exclusion prefix, proving an exclusion is never read as coverage.
14. **Reinstated-file check:** hand-write `!docs/project` beside the positive entry `docs/project/PROJECT.md`, resume, and verify `PROJECT.md` is still absent from `## Resource Contents`, proving the stated limitation: a positive entry never outranks an exclusion, so reinstating one file under an excluded directory needs the other files excluded individually.
