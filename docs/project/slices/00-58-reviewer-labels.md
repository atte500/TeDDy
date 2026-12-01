# Slice: Reviewer Row Width and Full-Length Summary
- **Status:** Planned
- **Milestone:** Ad-hoc (00)
- **Depends On:** None
- **Specs:** None
- **Prototype:** [Reviewer row width probes](../../../spikes/debug/reviewer-label-width/probe_resize_and_scrollbar.py); looks-like prototype recorded in `spikes/prototypes/reviewer-labels/`
- **Component Docs:** [TextualPlanReviewer](../../architecture/adapters/inbound/textual_plan_reviewer.md)
- **Scope Slug:** `reviewer-labels`

## Goal
Make every reviewer action row end at the pane's measured width instead of at a fixed character count, and make the action's full description readable when the cursor rests on the row, so a truncated summary is never permanently unreadable and no row widens the tree sideways.

## Context
The defect has two halves that must be fixed together: a row is cut at a width unrelated to its pane, and the text it loses is reachable nowhere in the reviewer.

- `get_action_summary`: caps the summary at `MAX_LABEL_LENGTH = 60` and appends a literal `...`. That budget has no relationship to the pane, because `format_node_label` also spends cells on the selection prefix, the action type, the en dash separator, and the ` *modified` marker. Measured at a 120-column terminal the left pane offers 74 content cells (70 after guides), yet today's row renders 73 label cells against a `virtual_size` of 77 and raises a horizontal scrollbar; at 80 columns the pane offers 44 and the row still renders 73. The cap therefore cuts too late on any normal terminal and would cut too early in a pane wider than the cap plus overhead. No test pins the cap, so the suite currently states nothing about where a summary ends.
- `Tree.render_label`: returns `Text.assemble(prefix, styled_label)`, and `Tree.get_label_width` calls it and returns `cell_len`, which the tree's line builder sums with the guide width to set `virtual_size`. One override therefore governs painting and layout together, and an over-wide label does not clip: it widens the canvas and raises a horizontal scrollbar, measured at 120, 80, and 60 columns.
- Guide arithmetic: a row's guide cells are `(hops from the node to the tree root − 1) × guide_depth`, measured as 4 at a depth-2 leaf with `show_root=False`.
- Row budget: `content_size.width` already excludes the pane inset (74 at a 120-column terminal), so a row's label budget is `content_size.width − guide cells − scrollbar cells`.
- Resize: a truncating `render_label` holds `virtual_size` at the pane width with the horizontal scrollbar off across 120 → 60 → 120 (`virtual_size` 74 → 35 → 74), so Textual rebuilds and re-measures on a width change and no resize handler is owed. The alternative was rejected on measurement: baking a shorter label onto the node leaves `virtual_size` stale at 77 against 74 and keeps the scrollbar.
- Scrollbar reserve: the vertical scrollbar measures 2 cells and the canvas is sized in one pass, so the reserve must be unconditional. Gating it on `show_vertical_scrollbar` would let a height-only resize introduce a scrollbar without invalidating the built lines, leaving every row two cells too wide with no resize to repair it. Over-reserving cannot cause overflow, so two standing cells are the cheaper side of that trade.
- Ellipsis: `Text.truncate(n, overflow="ellipsis")` yields exactly `n` cells including the single-cell ellipsis and keeps the label's markup span, so a truncated row keeps its status colour.
- `resolve_action_parameters`: strips `description` with the comment "Hide description from the detail view to reduce clutter", so the text a truncated row loses appears nowhere in the reviewer. Clutter was bought by making a row permanently unreadable.
- `_render_action_data_detail` is the only reader of the resolved map, so a re-admitted description row's blast radius is one pane.
- Edit routing: the parameter-selection router sends every key except `path` to a modal or the external editor and then calls `_apply_param_edit(action, key, new_value)`, which writes `action.params[key]` with no special case. A description row would therefore write `action.params["description"]`, a map no label reads, while `action.description` — the field `format_node_label` builds the row from — stayed stale. The row needs an explicit read-only guard at that one decision point.
- `TuiDriver.interaction()`: mounts `run_test()` with no size, so a reviewer test observes Textual's default 80×24 terminal and cannot state a pane width.
- `test_action_parameter_resolution.py`: its four fixtures set no description, so inserting a non-empty description as the first resolved row leaves both `list(resolved)` assertions valid.

## Scenarios
> As a reviewer, I want a long action row to end at the pane's edge so that reading the plan never scrolls sideways.

```gherkin
Given a plan whose action description is longer than the left pane can show
When I open the plan reviewer on a terminal narrower than the description
Then the row ends inside the pane with an ellipsis and the tree shows no horizontal scrollbar
```

> As a reviewer, I want the full description when my cursor rests on a row so that a truncated summary is still readable before I approve.

```gherkin
Given an action whose row is truncated
When I park the cursor on that row
Then the detail pane's first row is the action's complete description
```

> As a reviewer, I want the modified marker to survive a cut so that an edited action never looks untouched.

```gherkin
Given a modified action whose description overflows the pane
When I read its row
Then the row ends with the modified marker after the ellipsis
```

## Edge Cases
- **Zero budget**: If the measured content width or scrollbar size is zero, then the label is returned untruncated, because zero means the pane has not been laid out yet and a zero-width cut would erase every row.
- **Exact fit**: If the label's cell length equals the budget, then no ellipsis is added, because the row already fits and an ellipsis would claim text was removed.
- **Modified marker**: If the label ends with the marker, then the marker's cells are reserved first and it is re-appended after the cut, because the marker is the only visual cue that an action was edited.
- **Deep row**: If a row sits deeper in the tree, then its budget shrinks by one `guide_depth` per level, because the guide prefix spends those cells.
- **Visible vertical scrollbar**: If the tree overflows its height, then the scrollbar's cells are already reserved, because the reserve is unconditional and over-reserving cannot overflow.
- **Non-action row**: If the row is a context path or a rationale title, then the same budget truncates it, because one measured cut governs every row and the full value stays reachable on focus.
- **Markup-bearing row**: If the label carries a status style, then the truncation keeps the span, because the ellipsis is applied to the assembled text rather than to its plain string.
- **Empty description**: If an action carries no description, then no description row renders and the type's own key order is unchanged, because a blank row states nothing.
- **Description present**: If an action carries a description, then it renders as the first detail row, because it is the action's identity rather than one of its parameters.
- **Description row selected**: If the reviewer selects the description row, then a notice explains it is read-only and neither `action.params` nor `action.modified` changes, because the row is not a parameter.
- **Executed action**: If the action has executed, then its description row still renders while content, queries, command, and edits stay hidden, because the identity is not clutter.
- **Wide terminal**: If the pane can show the whole summary, then no ellipsis appears at all, because the fixed character budget is gone.

## Key Unknowns
The technical and harness questions are closed and recorded under `Context`: guide and scrollbar arithmetic, the row budget's starting width, the choice between a truncating `render_label` and a relabelled node, the resize behaviour of `virtual_size`, and Rich's ellipsis and span behaviour were all measured on a mounted `ActionTree`, while `get_action_summary`'s fallback, `_apply_param_edit`'s unconditional write, `_render_action_data_detail`'s sole readership of the resolved map, the sizeless mount in `TuiDriver.interaction()`, and the description-free fixtures in `test_action_parameter_resolution.py` were read from the shipping modules.

What remains is how the measured result reads on screen, which no cell count answers. A looks-like prototype renders the layout at 120, 80, and 60 columns and records a verdict per item below before any production file changes.

- [ ] [Functional] Truncated row legibility: Whether a row cut mid-word reads as an intentional truncation rather than a corrupted label, and whether the ellipsis should back off to the last whole word. The measurement cuts mid-word (`consectetur` → `cons…`). Design Sensitivity: if a mid-word cut reads as broken → the cut backs off to the last whole word before the ellipsis; if it reads as intentional → the measured budget ships unchanged.
- [ ] [Functional] Marker versus summary at narrow widths: Whether reserving the modified marker's cells leaves a summary still long enough to identify the action. The measurement leaves `lorem ip *modified` at a 40-column terminal. Design Sensitivity: if the summary degrades past recognition → the marker drops below a threshold width and the summary keeps its cells; if the marker must always show → the summary absorbs the loss and no threshold rule is needed.
- [ ] [Functional] Description row weight: Whether the description as the first detail row reads as the action's identity rather than as one more parameter above the real ones. Design Sensitivity: if it reads as a parameter → the row needs a distinguishing treatment (a separator, a dimmed key, or no key prefix at all); if it reads as identity → the plain first row ships as specified.
- [ ] [Functional] Read-only affordance: Whether a notification alone communicates that the description row cannot be edited, or the row must look inert before it is ever selected. Design Sensitivity: if a notification suffices → the router guard notifies and nothing else changes; if not → the row gains a static cue and the guard's message is rewritten to match it.

## Impact
1. `[EXTEND]` `tests/harness/drivers/tui_driver.py` — optional `size` on `interaction()`, forwarded to `run_test()` only when supplied, so a reviewer test can state the pane width it drives.
2. `[EXTEND]` `textual_plan_reviewer_helpers.py` — declare `MODIFIED_MARKER` and `DESCRIPTION_DETAIL_KEY`, the two literals the truncation must reserve and the router must refuse.
3. `[EXTEND]` `textual_plan_reviewer_widgets.py` — add the `row_label_budget(tree, node)` helper owning the width arithmetic, and override `ActionTree.render_label` to cut each row at that budget.
4. `[EXTEND]` `textual_plan_reviewer_execution.py` — insert the description as the first resolved parameter when it is non-empty, leaving the executed-state pruning untouched.
5. `[MIGRATE]` `textual_plan_reviewer_helpers.py` — `get_action_summary` returns the whole summary, and `format_node_label` appends its marker through `MODIFIED_MARKER`, with the row shape otherwise unchanged.
6. `[MIGRATE]` `textual_plan_reviewer_logic.py` — the parameter-selection router refuses the description row and notifies, so a focused summary cannot be written into a parameter map.
7. `[PRUNE]` `MAX_LABEL_LENGTH` — removed together with the cut it sizes, once `get_action_summary` no longer needs a budget and the tree owns the only one.

## Deliverables

- [ ] **Harness** - Add an optional `size` to `TuiDriver.interaction()` and forward it to `run_test()`, defaulting to `None` so every existing call mounts exactly as before.
- [ ] **Refactor** - Declare `MODIFIED_MARKER` and `DESCRIPTION_DETAIL_KEY` in the helpers module and route `format_node_label`'s marker through the constant, with no behaviour change.
- [ ] **Adapter** - Override `ActionTree.render_label` to truncate each row at its measured budget, with the arithmetic in a `row_label_budget` helper, the modified marker's cells reserved and re-appended, and a zero budget returning the label untouched; record the budget contract in the reviewer component doc beside the existing gutters.
- [ ] **Adapter** - Return the whole summary from `get_action_summary` and prune `MAX_LABEL_LENGTH`, whose only reader it was.
- [ ] **Adapter** - Re-admit the description as the first resolved parameter when it is non-empty, dropping the seven now-redundant `description` entries and the strip line from the type map, and state the description row in the component doc.
- [ ] **Migration** - Short-circuit the parameter-selection router on the description row so it notifies instead of writing `action.params["description"]`.

The order keeps every commit green and never widens a row past its pane: the harness seam makes the observation possible, the constants precede the truncation that reads them, the truncation lands while rows are still capped so it can only shorten them, and only then does the cap removal let a summary grow. The description row and its guard follow, because a row that could be written into a parameter map would diverge silently.

## Implementation Notes
Two design forks were settled before implementation and are not open questions. The cut lives in a truncating `render_label` rather than in a relabelled node, because the node flavour leaves `virtual_size` stale and the horizontal scrollbar on. And the description row is read-only rather than editable, because `action.description` is presentation that no execution path consumes, so marking an action modified for an edit that changes nothing executable would mislead the reviewer.

A looks-like prototype precedes the first deliverable: the four `[Functional]` unknowns above are settled by rendering the measured layout at 120, 80, and 60 columns, and each verdict is recorded here, so the Developer implements an appearance that has already been seen rather than one inferred from cell counts.

Implementation notes are recorded here as the deliverables land.

## Verification
1. **Long row stays inside the pane:**
   Run `teddy start` on a plan carrying an action with a long description, open the plan reviewer, and shrink the terminal to 80 columns.
   Confirm the action row ends with an ellipsis inside the left pane and no horizontal scrollbar appears.
2. **Full description on focus:**
   Park the cursor on that action.
   Confirm the detail pane's first row is the action's complete description.
3. **Read-only description:**
   With the right pane focused on the description row, press enter, then `e`.
   Confirm a notice explains the row is read-only, no editor or modal opens, and the action shows no modified marker.
4. **Modified marker survives the cut:**
   Edit any parameter of an action whose description overflows the pane, then read its row.
   Confirm the row ends with the modified marker after the ellipsis.
5. **Resize re-truncates:**
   Widen the terminal to 140 columns and narrow it back to 60.
   Confirm more of the summary appears when wide, less when narrow, and no horizontal scrollbar appears at either size.
6. **Nothing else widened:**
   Park the cursor on a long context path and on a rationale title.
   Confirm each row also ends inside the pane while the detail pane states the full value.
