# Slice: Reviewer Row Width and Editable Description
- **Status:** Completed
- **Milestone:** Ad-hoc (00)
- **Depends On:** None
- **Specs:** None
- **Prototype:** [`editable_description.py`](../../../../spikes/prototypes/reviewer-labels/editable_description.py) (the approved shape) and [`looks_like.py`](../../../../spikes/prototypes/reviewer-labels/looks_like.py) (the row-width verdicts), with the earlier width probes in [`reviewer-label-width`](../../../../spikes/debug/reviewer-label-width/probe_resize_and_scrollbar.py)
- **Component Docs:** [TextualPlanReviewer](../../../architecture/adapters/inbound/textual_plan_reviewer.md)
- **Scope Slug:** `reviewer-labels`

## Goal
Make every reviewer row end at the pane's measured width instead of at a fixed character count, and make each action's full description readable and correctable in the detail pane's last row, so a truncated summary is never permanently unreadable and no row widens the tree sideways.

## Context
The truncation half is measured against a mounted tree rather than derived, and the description half ships as an ordinary editable row in the detail pane.

- `get_action_summary`: caps the summary at `MAX_LABEL_LENGTH = 60` and appends a literal `...`. That budget has no relationship to the pane, because `format_node_label` also spends cells on the selection prefix, the action type, the en dash separator, and the ` *modified` marker. Measured at a 120-column terminal the left pane offers 74 content cells (70 after guides), yet today's row renders 73 label cells against a `virtual_size` of 77 and raises a horizontal scrollbar; at 80 columns the pane offers 44 and the row still renders 73. The cap therefore cuts too late on any normal terminal and would cut too early in a pane wider than the cap plus overhead. No test pins the cap, and `git grep` finds exactly one production reader — `get_action_summary` in the same module, with the only other occurrence in a debug replica under `spikes/`, which the quality gates exclude — so the prune is contained.
- `Tree.render_label`: returns `Text.assemble(prefix, styled_label)`, and `Tree.get_label_width` calls it and returns `cell_len`, which the tree's line builder sums with the guide width to set `virtual_size`. One override therefore governs painting and layout together, and an over-wide label does not clip: it widens the canvas and raises a horizontal scrollbar, measured at 120, 80, and 60 columns.
- Guide arithmetic: a row's guide cells are `(hops from the node to the tree root − 1) × guide_depth`, measured as 4 at a depth-2 leaf with `show_root=False`.
- Row budget: `content_size.width` already excludes the pane inset (74 at a 120-column terminal), so a row's label budget is `content_size.width − guide cells − scrollbar cells`.
- Resize: a truncating `render_label` holds `virtual_size` at the pane width with the horizontal scrollbar off across 120 → 60 → 120 (`virtual_size` 74 → 35 → 74), so Textual rebuilds and re-measures on a width change and no resize handler is owed. The alternative was rejected on measurement: baking a shorter label onto the node leaves `virtual_size` stale at 77 against 74 and keeps the scrollbar.
- Scrollbar reserve: the vertical scrollbar measures 2 cells and the canvas is sized in one pass, so the reserve must be unconditional. Gating it on `show_vertical_scrollbar` would let a height-only resize introduce a scrollbar without invalidating the built lines, leaving every row two cells too wide with no resize to repair it. Over-reserving cannot cause overflow, so two standing cells are the cheaper side of that trade.
- Ellipsis: `Text.truncate(n, overflow="ellipsis")` yields exactly `n` cells including the single-cell ellipsis and keeps the label's markup span, so a truncated row keeps its status colour.
- `resolve_action_parameters`: strips `description` from every type's key list with the comment "Hide description from the detail view to reduce clutter", so the text a truncated row loses appears nowhere in the reviewer. It is the single source of the detail pane's rows (`_render_action_data_detail` is its only production reader), and it appends an executed action's own `status` and `failed_command` rows before returning, so a description appended after those rows is last in both states — measured on an executed `EXECUTE` action as `['allow_failure', 'background', 'timeout', 'tail', 'description']`.
- Edit routing: a selected parameter row resolves through exactly three arms — the `path` modal, `launch_editor` for a value carrying a newline or longer than `MAX_INLINE_PARAM_LENGTH` (100 characters), and `ParameterEditModal` otherwise — and every arm writes back through `_apply_param_edit`, which stores `action.params[key]`. Measured, `_apply_param_edit(action, "description", "Edited text")` writes `params['description']` while `action.description` stays `'Original text'` and the row label is unchanged: a description routed through that funnel is a silent no-op, because `format_node_label` reads the field. A long value never harvests through `pending_temp_file` on this route, since `launch_editor` owns its own temp file and returns the edited text.
- Snapshot and revert: `handle_mount_logic` snapshots `action._original_params` once per action, and `handle_revert` restores `action.params` from it while clearing `modified` and `modified_fields`. Neither touches `action.description`, so an edited description would survive a revert that just told the reviewer the action was pristine.
- `TuiDriver.interaction()`: mounts `run_test()` with no size, so a reviewer test observes Textual's default 80×24 terminal and cannot state a pane width.
- `test_action_parameter_resolution.py`: its four fixtures set no description and assert `list(resolved)`, so appending a description row for a described action leaves every existing assertion valid.
- Framework-claimed names: a `Tree`, `Static`, `Strip`, or `App` subclass may only introduce attribute names Textual does not already claim. `_nodes` is the DOM registry on every app and widget — shadowing it makes `query_one` raise `NoMatches` and shutdown crash on `_clear` — `scroll_offset` is `ScrollView`'s setter-less property, `Static` has no `renderable` (read `content`), and `Strip` spells its width `cell_length`. A line-less node also moves nowhere under `move_cursor`, so a cursor move onto a row the tree has not built is deferred with `call_after_refresh`.

## Scenarios
> As a reviewer, I want a long action row to end at the pane's edge so that reading the plan never scrolls sideways.

```gherkin
Given a plan whose action description is longer than the left pane can show
When I open the plan reviewer on a terminal narrower than the description
Then the row ends inside the pane with an ellipsis and the tree shows no horizontal scrollbar
```

> As a reviewer, I want the action's full description in the detail pane's last row so that a truncated summary is still readable before I approve.

```gherkin
Given an action carrying a description
When I park the cursor on that row
Then the detail pane's last row is the action's complete description
```

> As a reviewer, I want to correct a description so that the row I approve states what the action will really do.

```gherkin
Given an action whose description is wrong
When I edit the description row and submit new text
Then the action's row states the new text and carries the modified marker
And reverting restores the description the action was mounted with
```

## Edge Cases
- **Zero budget**: If the measured content width or scrollbar size is zero, then the label is returned untruncated, because zero means the pane has not been laid out yet and a zero-width cut would erase every row.
- **Exact fit**: If the label's cell length equals the budget, then no ellipsis is added, because the row already fits and an ellipsis would claim text was removed.
- **Modified marker above the floor**: If the label ends with the marker and the budget still leaves at least one summary character beside the whole identity prefix, then the marker's cells are reserved first and it is re-appended after the cut, because the marker is the only visual cue that an action was edited.
- **Modified marker below the floor**: If reserving the marker would leave no summary character, then the marker is dropped and the summary keeps the cells, because a row that names its action is more useful than a marker over an empty summary. Measured, the marker is painted at 120 and 80 columns and dropped at 60.
- **Deep row**: If a row sits deeper in the tree, then its budget shrinks by one `guide_depth` per level, because the guide prefix spends those cells.
- **Visible vertical scrollbar**: If the tree overflows its height, then the scrollbar's cells are already reserved, because the reserve is unconditional and over-reserving cannot overflow.
- **Non-action row**: If the row is a context path or a rationale title, then the same budget truncates it, because one measured cut governs every row and the full value stays reachable on focus.
- **Markup-bearing row**: If the label carries a status style, then the truncation keeps the span, because the ellipsis is applied to the assembled text rather than to its plain string.
- **Empty description**: If an action carries no description, then no description row renders and the type's own key order is unchanged, because a blank row states nothing.
- **Description present**: If an action carries a description, then it renders as the last detail row, after an executed action's own status rows, because the row is appended once the resolver has produced everything else.
- **Description edited**: If the reviewer edits the description row, then `action.description` is written and `action.params` is untouched, because the row label reads the field and a write into the parameter map would change nothing visible.
- **Description reverted**: If the reviewer reverts a modified action, then the description returns to the text captured at mount and the marker clears with it, because a revert that left the edit behind would tell the reviewer the action is pristine when it is not.
- **Executed action**: If the action has executed, then its description row still renders while content, queries, command, and edits stay hidden, because the identity is not clutter.
- **Wide terminal**: If the pane can show the whole summary, then no ellipsis appears at all, because the fixed character budget is gone.

## Key Unknowns
Every technical and harness question is closed and recorded under `Context`: guide and scrollbar arithmetic, the row budget's starting width, the choice between a truncating `render_label` and a relabelled node, the resize behaviour of `virtual_size`, Rich's ellipsis and span behaviour, `get_action_summary`'s fallback, `_apply_param_edit`'s unconditional write, `_render_action_data_detail`'s sole readership of the resolved map, the sizeless mount in `TuiDriver.interaction()`, and the description-free fixtures in `test_action_parameter_resolution.py`.

All four functional questions were settled by a looks-like prototype rendering the measured layout at 120, 80, and 60 columns and then played by hand in a real terminal, so the Developer implements an appearance that has already been seen.

- [x] [Functional] Truncated row legibility: A mid-word cut reads as intentional truncation, and the whole-word back-off destroys text rather than improving it. Measured at 120/80/60, the mid-word cut fills the budget exactly (68/42/29 cells), while back-off leaves 3–5 cells unspent and collapses `EDIT`'s summary to `EDIT –…` at 60 columns, which no longer names the action. Design sensitivity resolved toward the measured budget shipping unchanged, and the reviewer approved it.
- [x] [Functional] Marker versus summary at narrow widths: Reserving the marker is free at 120 and 80 columns and destructive below them. Measured, `always` renders `EDIT – … *modified` at budget 22 (summary gone) and `E… *modified` at budget 16 (action type gone), against `drop-below`'s `EDIT – Short-circ…` and `EDIT – Shor…`. A width constant would be wrong because `[✓] EDIT – ` is 11 cells while `[✓] RESEARCH – ` is 15, so the rule is per row. Design sensitivity resolved toward the drop branch: the marker's cells are reserved only while at least one summary character survives beside the whole identity prefix, which paints the marker at 120 and 80 columns and drops it at 60 — accepted by the reviewer.
- [x] [Functional] Description row weight: A keyed description row is shaped exactly like the `path` row beneath it — same widget, same bold key, same colon, same selection highlight — and both width-blind treatments fail: a dimmed key is byte-identical to a plain key in painted text, and a fixed 24-cell separator clips to 14 cells inside a 17-cell pane at 60 columns. Design sensitivity resolved away from both: the row ships as an ordinary keyed entry, and the reviewer's own instruction moved it to the last position and made it editable rather than read-only.
- [x] [Functional] Read-only affordance: Dissolved rather than answered, because the row is editable. It was measured first for the read-only shape the reviewer rejected: the notice lands in a five-second toast absent from the painted pane, and because a style is not a readable cue the visible alternatives carry words — `(read-only)` inline costs half the lines of a tagged key (1 line against 2 at 60 columns, 2 against 4 at 40). Design sensitivity resolved to no read-only row, no router refusal, and no affordance question left to answer.

## Impact
1. `[EXTEND]` `tests/harness/drivers/tui_driver.py` — optional `size` on `interaction()`, forwarded to `run_test()` only when supplied, so a reviewer test can state the pane width it drives.
2. `[EXTEND]` `textual_plan_reviewer_helpers.py` — declare `MODIFIED_MARKER` and `DESCRIPTION_DETAIL_KEY`, route `format_node_label`'s marker through the constant, snapshot `_original_description` at mount, write `action.description` for that key in `_apply_param_edit`, and restore it in `handle_revert`.
3. `[EXTEND]` `textual_plan_reviewer_widgets.py` — add the `row_label_budget(tree, node)` helper owning the width arithmetic, and override `ActionTree.render_label` to cut each row at that budget while reserving the modified marker above its floor.
4. `[EXTEND]` `textual_plan_reviewer_execution.py` — append the description as the last resolved row when it is non-empty, after the executed-state rows, leaving that pruning untouched.
5. `[MIGRATE]` `textual_plan_reviewer_helpers.py` — `get_action_summary` returns the whole summary, so the tree owns the only budget.
6. `[PRUNE]` `MAX_LABEL_LENGTH` — removed together with the cut it sizes, once `get_action_summary` no longer needs a budget; its single production reader is what makes the prune contained.

## Deliverables

- [x] **Harness** - Add an optional `size` to `TuiDriver.interaction()` and forward it to `run_test()` only when supplied, defaulting to `None` so every existing call mounts exactly as before.
- [x] **Adapter** - Declare `MODIFIED_MARKER` and `DESCRIPTION_DETAIL_KEY` in the helpers module and route `format_node_label`'s marker through the constant, with no behaviour change.
- [x] **Adapter** - Override `ActionTree.render_label` to truncate each row at its measured budget, with the arithmetic in a `row_label_budget` helper, the modified marker reserved above its floor and re-appended after the cut, and a zero budget returning the label untouched; record the budget contract in the reviewer component doc beside the existing gutters.
- [x] **Adapter** - Return the whole summary from `get_action_summary` and prune `MAX_LABEL_LENGTH`, whose only reader it was.
- [x] **Adapter** - Append the description as the last resolved row when it is non-empty, so it follows an executed action's own status rows, and state the row in the component doc.
- [x] **Migration** - Route the description edit to `action.description` instead of the parameter map, snapshot the mounted text beside `_original_params`, and restore it on revert.
- [x] **Cleanup** - Remove the seven `description` entries from `resolve_action_parameters`' type key lists together with the filter that cancels them and its now-false comment, so one place decides which parameter keys the pane renders.

The order keeps every commit green and never widens a row past its pane: the harness seam makes the observation possible, the constants precede the truncation that reads them, the truncation lands while rows are still capped so it can only shorten them, and only then does the cap removal let a summary grow. The description row follows, and its edit route last, because a row that wrote into a parameter map would change nothing visible.

## Implementation Notes
Three forks were settled during prototyping and are not open questions.

The cut lives in a truncating `render_label` rather than in a relabelled node, because the node flavour leaves `virtual_size` stale and the horizontal scrollbar on. Widening the focused row instead failed outright: the tree builds its lines before the cursor moves, so an override that widens only for `cursor_node` never reaches `virtual_size`, and the row is silently clipped with no ellipsis and no scrollbar. A cut in `render_label` cannot corrupt what a node stores, because the base implementation starts from `node._label.copy()`.

A tree row cannot span two lines at all — a three-line label renders as one line and `get_label_width` measures only its first fragment — so "expand the description in place" was never available as a label change. That retired both inline shapes: transient child rows cost an extra guide level and one more line at every width (6 lines at 60 columns against a peek strip's 5) while pushing sibling actions off screen, and a peek strip took its height from the tree. Scrolling the focused row inside its own budget was built and verified — `virtual` held at the pane width with no horizontal scrollbar, and the tail reachable at every offset — and then rejected by preference in favour of the plain row below, so it ships in no form. It is recorded as rejected, not as failed.

The description is an ordinary editable row in the detail pane's last position rather than a read-only first row: `action.description` is presentation no execution path consumes, and the reviewer asked to be able to correct it. The marker floor ships as measured — the marker's cells are reserved only while at least one summary character survives beside the whole identity prefix, which paints the marker at 120 and 80 columns and drops it at 60. A looser floor that would have kept it at 60 was considered and never rendered, so it stays an option rather than evidence.

Two framework facts cost real time and belong to the Developer: an `App` or widget subclass may only introduce attribute names Textual does not claim (`_nodes` is the DOM registry, `scroll_offset` is a setter-less `ScrollView` property, `Static` has no `renderable`, and `Strip` spells its width `cell_length`), and an unchanged row repaints only when its label is re-assigned through `set_label` — `Tree.refresh_line`, `Tree.refresh_lines`, and `Tree.refresh` leave it painted as it was.

Implementation notes are recorded here as the deliverables land.

### Harness — `TuiDriver.interaction(size=...)`

`App.run_test`'s measured signature is `(*, headless=True, size: tuple[int, int] | None = (80, 24), ...)`: the default is the tuple, not `None`, so the two values are distinct requests and the seam omits the keyword rather than forwarding `None`. Every existing caller therefore makes byte-for-byte the same mount it made before, and only a scenario that states a width passes one.

Two tests pin the seam in `tests/suites/unit/test_tui_driver.py`, one per branch: `test_interaction_omitting_a_size_mounts_textuals_default_terminal` asserts the mounted `pilot.app.size` is `80 × 24` (so a future Textual change to that default fails here rather than inside a pane-width scenario), and `test_interaction_mounts_the_size_the_scenario_states` drives `size=(120, 40)` — distinct width and height, so a swapped forward fails instead of passing on a coincidence.

### Adapter — shared label constants

`MAX_LABEL_LENGTH` was not the only budget the label carried as a literal. The modified suffix `" *modified"` had exactly one occurrence across `src` and `tests`, so nothing pinned it: the formatter appended a private string, and deliverable 3's cut would reserve cells for a constant it could not check against the producer. Declaring `MODIFIED_MARKER` turns that suffix into the contract between the producing formatter and the truncating widget — a divergence would let the cut drop the reservation and leave an edited action reading as untouched.

`test_modified_label_appends_the_shared_marker` is therefore written before the cut exists, not after: it asserts a modified row's label is exactly the unmodified label plus `MODIFIED_MARKER`, and that the constant equals the `" *modified"` the prototype measured at 10 cells. Verified as a true Red first — the new test failed with `ImportError: cannot import name 'MODIFIED_MARKER'` while the enum test continued to pass.

`DESCRIPTION_DETAIL_KEY` is declared here but asserted nowhere, deliberately. An equality check over a constant no code reads yet would prove only that a string equals itself; the key earns its test when deliverable 5 renders the row under it and deliverable 6 writes through it, where a wrong value changes something a reviewer can see.

### Adapter — truncating `render_label`

The cut landed in `ActionTree.render_label`, so one override governs painting and layout together. Three pieces compose it: `row_label_budget(tree, node)` owns `content_size.width − max(0, edges_to_root(node) − 1) × guide_depth − SCROLLBAR_RESERVE`, `identity_cells(label)` measures the cells a row spends before its summary begins, and the override decides whether the modified marker's cells are reserved.

One extraction rode along, because the floor cannot be stated without it. The identity prefix is only measurable if the separator between an action's type and its summary has one source of truth, so `ACTION_LABEL_SEPARATOR` was declared in the helpers module and all three label states were routed through it byte-identically. A floor comparing cells against a separator the widget re-derived would be a second source of truth for the value the cut measures against. `check-reviewer-formatting` passes on all files with the en dash extracted, so the three-state en dash form and the pane gutters survive it.

`MINIMUM_SUMMARY_CELLS` names the `+ 9` the prototype measured rather than leaving it inline: the floor is `identity_cells + 9` because that is the value the reviewer accepted while playing the prototype, and a looser floor would keep the marker at 60 columns and contradict the documented `marker_reserved_above_floor` behaviour.

Verified as a true Red first — `test_reviewer_row_width.py` failed with `ImportError: cannot import name 'row_label_budget'`. Its first Green run then failed two tests, both in the new file's own `_leaf` helper, whose loop built `depth - 1` parent links while its docstring promised `depth` hops: `edges_to_root` saw one hop instead of two, so the guide cells collapsed to zero and the budget came out 72 against the expected 68. The mounted branch — `test_row_budget_matches_the_measured_pane`, 120/80/60 → 68/42/29 — passed throughout, which is what proved production's arithmetic matches the slice's measured table and the helper was the defect. Classified Local Flaw, repaired by counting the links the docstring promises; no production change was owed. The file passes 11 tests and the full suite reports 3105 passed, 5 skipped.

### Adapter — whole summary, one budget
Before this deliverable the summary could be truncated twice: once by a fixed
60-cell character budget with a literal `...`, and again by the tree at the
pane's measured width. The two were unsatisfiable together - the fixed one cut
too late on any normal terminal and would cut too early in a pane wider than
itself - so the character budget is gone and the tree owns the only one. That
inversion, not the deleted constant, is the fact a reader cannot recover from
the diff.

The cap was entirely unguarded, which is why the removal needed a test rather
than a green suite. Measured by grep: the constant had exactly one production
reader (`get_action_summary` itself) and appeared in no test; `get_action_summary`
had no test caller either, being read from `format_node_label` alone. A deletion
covered by nothing is green by construction, and nothing would distinguish a
summary that had been silently cut from one that had not.

`test_action_summary_is_returned_whole` is parameterized over both summary
sources, because the cut sat after both branches: a long description, and a long
`path` fallback - the branch every CREATE and EDIT row without a description
takes, and therefore the one a reviewer most often sees truncated. The assertion
is equality with the whole summary rather than a search for an appended `...`,
because equality is strictly stronger and pins no implementation detail.

Verified as a true Red first: both parametrized cases failed, their diffs showing
values ending `...`, while the two label tests kept passing, so the failure
isolated the cap rather than the label pipeline. No negative assertion that the
constant is absent was added, because a test naming deleted code proves only
that a name is gone. After Green the two touched suites pass 15 tests together
and the full suite reports 3107 passed, 5 skipped.

### Adapter — description as the last resolved row
The row is appended once `resolve_action_parameters` has produced everything
else, never inside its key loop. In-loop would put a described executed action's
description above its own `status` row, because the executed branch writes
`status` and a conditional `failed_command` before returning; after that branch
the pane reads `[…, 'status', 'description']` in one state and
`[…, 'description']` in the other.

The existing coverage was measured rather than recalled, and the slice's
`Context` was partly wrong about it: of the four resolver tests, two assert an
exact key sequence (`MOVE` → `["source", "destination"]`, `DELETE` →
`["path", "recursive"]`) and two assert single keys, and none sets a
description. Appending a described row is therefore invisible to all four, which
is what let this deliverable land without rewriting an existing expectation.

The executed ordering case constructs a real `ActionLog` because that branch
writes `status` only when `action.action_log` is set. Setting `executed = True`
alone would leave the map without the row the assertion exists to pin, so the
test would pass while checking nothing.

The undescribed case is green before Green by design: it is the guard that keeps
a blank row off the pane, so it cannot fail against a resolver that appends
nothing, and it is what stops a future "always append" refactor from adding an
empty row.

Red was observed as 3 failed, 5 passed, the failures reading `'status' ==
'description'` where the pane expected the description last. After Green the
resolver suite passes 8 and the full suite reports 3111 passed, 5 skipped.

One hygiene fix rode along: the file reached `resolve_action_parameters` through
`textual_plan_reviewer_logic`, which imports it for its own use, so the test now
names the module that defines it. A test reaching a function through another
module's import graph breaks for reasons unrelated to behaviour.

### Migration — description edit route and revert
`_apply_param_edit` gained one branch, placed first so the description can never
reach the map write: `if key == DESCRIPTION_DETAIL_KEY: action.description =
str(new_val)`, ahead of the list-key and boolean-coercion arms. That ordering is
the entire route. The key exists in the resolver's parameter lists and nowhere
in `action.params`, so the `else` arm it used to fall into wrote a map no row
label reads, which is why an edited description was a silent no-op.

The mount snapshot mirrors the existing one rather than adding a traversal.
`handle_mount_logic` already snapshots `_original_params` inside its per-action
loop under a `hasattr` guard, so `_original_description` joins it on the next
line pair under the same guard, and `handle_revert` restores the field beside the
params restore. The text and the marker therefore clear together, which is the
fact that matters: a revert that cleared the marker while leaving the edit behind
would tell the reviewer the action is pristine when it is not.

No router change was owed, and that was measured rather than assumed.
`handle_list_view_selected` raises `action.modified` and appends the key to
`modified_fields` itself after calling the funnel, and only `"path"` is
special-cased there, so the description row already took the existing
editor-or-modal arm and inherited the marker for free.

Verified as a true Red first: 2 failed, 23 passed, the write-target diff reading
`'Create the cache adapter' == 'Create the cache port'` and the revert case
showing the edited text still in place after `r`. After Green the three reviewer
suites pass 44 tests together and the full suite reports 3113 passed, 5 skipped.

The revert case writes the field by hand instead of routing an edit through the
funnel, so it fails only on the restore: a case driving both would pass or fail
for two reasons and isolate neither.

This is a Migration, so the coverage extends
`test_textual_plan_reviewer_helpers.py`, the suite that already imports from the
module owning the funnel, rather than creating a second behavioural file for a
seam it already tests.

### Verification — quality audit

Three audits ran over the six committed deliverables, and one slice-scoped
finding came back to be discharged before the slice can close.

Production doubles: none. Every value a row, a pane, or a report displays comes
from the plan, the action, or the resolver itself, so no skeleton response or
hardcoded stand-in survives in `src/`.

Upstream and downstream: every symbol the slice introduced has a live production
caller — `row_label_budget`, `identity_cells`, `SCROLLBAR_RESERVE`, and
`MINIMUM_SUMMARY_CELLS` inside `ActionTree.render_label`; `ACTION_LABEL_SEPARATOR`,
`MODIFIED_MARKER`, and `DESCRIPTION_DETAIL_KEY` across the label formatter, the
resolver, and the edit funnel; `_original_description` at both the mount snapshot
and the revert restore. Nothing is orphaned, and `git grep` finds
`MAX_LABEL_LENGTH` nowhere in `src/` or `tests/`.

Test-suite hygiene: the contracts sit one per file rather than one per assertion
— the resolver suite owns the row and its ordering, the helpers suite owns the
edit route and the revert, the row-width suite owns the cut and the marker
floor, and the label suite owns the whole-summary contract. No two files exercise
the same execution path, and no banned double appears in any of the four.

The one finding is shadow logic this slice created by superseding rather than
rewriting. `resolve_action_parameters` still lists `"description"` in all seven
type key lists and removes it again one line later, under a comment stating that
the description is hidden "to reduce clutter". Before this slice that pair was
already redundant — the entry existed only to be cancelled — but a reader could
follow the comment. Now the description is rendered as the pane's last row, so
the comment states the opposite of shipped behaviour and the pair reads as two
places deciding which keys a pane shows. The entries and the filter are removed
together, which leaves the resolver with one.

The rule ratchet stays untouched, deliberately rather than by omission. A key
list whose entries a later filter cancels is a one-off leftover from a superseded
design, not a recurring anti-pattern, and a lint catching it would have to model
the resolver's whole body to see the cancellation.

### Cleanup — one source for the pane's keys

`resolve_action_parameters` no longer lists `description` among a type's keys,
and the filter that cancelled it is gone with it. The pair was coherent before
deliverable 5 — the entry existed only to be removed — but that deliverable made
it contradictory: the same function appends the description as the pane's last
row under `DESCRIPTION_DETAIL_KEY`, so the comment claiming the row was hidden
"to reduce clutter" stated the opposite of shipped behaviour while two places
appeared to decide which keys a pane shows. One place decides now, and the
comment beside the map states the reason the description is not a parameter
entry: it is appended under a key the actions do not carry, from the field the
row label reads.

The removal is behaviour-identical in every branch, traced rather than assumed.
A pending described action: the entry never survived the filter, and the field
is appended after the loop — same map. A pending undescribed action: no entry
and no append — same map. A `params`-borne `description` with no field: dropped
by the filter before, absent from the key list now — same map. An executed
described action: the executed branch's `status` and `failed_command` rows land
before the append either way, so the ordering the resolver suite pins is
untouched. The executed-state pruning block keeps its own still-true comment.

The existing coverage is asymmetric, and that asymmetry is what makes it a proof
rather than a formality. Removing the filter while leaving the entries would
surface an uncancelled `description` key in `list(resolved)` and fail
`["source", "destination"]` and `["path", "recursive"]` loudly. Removing both
leaves those assertions passing, because the filter had already degenerated into
an inert no-op. So the suite guards exactly the direction a reviewer could see
change, and no new test is owed: a Cleanup writes none, and an assertion that the
key is absent would prove only that a name is gone.

Verified against a measured baseline rather than a remembered one: the resolver
suite reported 8 passed before the edit and 8 after, and the full suite reported
3113 passed / 5 skipped on both sides, so no case was added, removed, or
silently skipped.

## Verification
1. **Long row stays inside the pane:**
   Run `teddy start` on a plan carrying an action with a long description, open the plan reviewer, and shrink the terminal to 80 columns.
   Confirm the action row ends with an ellipsis inside the left pane and no horizontal scrollbar appears.
2. **Full description in the last row:**
   Park the cursor on that action.
   Confirm the detail pane's last row is the action's complete description, after every parameter.
3. **Description is editable:**
   Focus that row in the detail pane and press enter.
   Confirm the external editor opens with the description, and that submitting a changed text updates both the action's row and its last detail row.
4. **Revert restores it:**
   With the action modified, press `r`.
   Confirm the description returns to its original text and the modified marker disappears with it.
5. **Modified marker survives the cut above the floor:**
   Edit any parameter of an action whose description overflows the pane, then read its row at 140 and at 80 columns.
   Confirm the row ends with the modified marker after the ellipsis. At 60 columns the marker is dropped by design and the summary keeps the cells.
6. **Resize re-truncates:**
   Widen the terminal to 140 columns and narrow it back to 60.
   Confirm more of the summary appears when wide, less when narrow, and no horizontal scrollbar appears at either size.
7. **Nothing else widened:**
   Park the cursor on a long context path and on a rationale title.
   Confirm each row also ends inside the pane while the detail pane states the full value.
