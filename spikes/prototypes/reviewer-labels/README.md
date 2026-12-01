# Reviewer Row Layout — Looks-Like Prototype (slice 00-58)

The geometry probe in `spikes/debug/reviewer-label-width/` measured cells. This renders the **appearance**, so the four Functional Key Unknowns in
[`docs/project/slices/00-58-reviewer-labels.md`](../../../docs/project/slices/00-58-reviewer-labels.md)
are settled by looking at discrete alternatives against the same plan at the same width, rather than by inferring an appearance from a cell count.

No production file is touched. Every shape the slice plans to build is cloned here so it can be seen first.

## Play with it

The approved shape, played by hand:

```bash
uv run python spikes/prototypes/reviewer-labels/editable_description.py
```

- `↑` / `↓` move the cursor; the detail pane follows.
- `e` appends ` (edited)` to the focused action's description — the row picks up `*modified` and the last pane row changes.
- `r` reverts it: the text returns and the marker disappears with it.
- `q` quits.

The same facts without mounting anything:

```bash
uv run python spikes/prototypes/reviewer-labels/editable_description.py --frames
uv run python spikes/prototypes/reviewer-labels/editable_description.py --wiring
```

## Files

| File | Role |
| :--- | :--- |
| `editable_description.py` | **The approved shape.** The description as an ordinary editable row, always last in the detail pane: it writes `action.description`, reverts from the mount snapshot, and reserves the modified marker above its floor. Playable, plus `--frames` and `--wiring`. |
| `looks_like.py` | The row-width renderer: four unknown families, each a set of knob-driven alternatives dumped as plain text, plus the `--expansion` family for the reveal shapes. |
| `marquee_reveal.py` | The hovering-row marquee: verified on a real terminal, then rejected by preference. Kept because its measurements are reproducible. |

## Running it

From the repository root:

```bash
# Interactive: mount the default layout on the real terminal
uv run python spikes/prototypes/reviewer-labels/looks_like.py

# Every alternative of every family at 120, 80 and 60 columns (36 frames)
uv run python spikes/prototypes/reviewer-labels/looks_like.py --scenario all

# One family
uv run python spikes/prototypes/reviewer-labels/looks_like.py --scenario legibility
uv run python spikes/prototypes/reviewer-labels/looks_like.py --scenario description

# The slice's own cited narrow case, and the bracket around the marker breakpoint
uv run python spikes/prototypes/reviewer-labels/looks_like.py --scenario marker --width 60 --width 50 --width 40
uv run python spikes/prototypes/reviewer-labels/looks_like.py --scenario readonly --width 120 --width 60 --width 40

# One tuned frame of your own instead of a family
uv run python spikes/prototypes/reviewer-labels/looks_like.py --description no-key --cue inline
uv run python spikes/prototypes/reviewer-labels/looks_like.py --cut whole-word --width 80

# Park the cursor on a different action to read its detail pane
uv run python spikes/prototypes/reviewer-labels/looks_like.py --scenario description --select modified
```

A frame prints the pane's content width, the row's budget, the row's measured cells, the tree's virtual width, and whether a horizontal scrollbar appeared — then the painted screen with a column ruler above it.

### Knobs

| Knob | Values | Default | What it decides |
| :--- | :--- | :--- | :--- |
| `--scenario` | `legibility` `marker` `description` `readonly` `all` | `all` | Which unknown family to render. |
| `--width` | repeatable integer | `120 80 60` | Terminal widths. The left pane takes `floor(width × 0.65)`. |
| `--height` | integer | `16` | Terminal height; affects only how many rows fit, never a width. |
| `--cut` | `mid-word` `whole-word` | `mid-word` | Whether an overflowing row backs off to its last whole word. |
| `--marker` | `always` `drop-below` | `always` | Whether the modified marker keeps its cells at narrow budgets. |
| `--marker-threshold` | integer budget | `40` | Budget below which `drop-below` yields the marker's cells. |
| `--description` | `parameter` `separator` `dimmed` `no-key` | `parameter` | How the description reads in the detail pane. |
| `--cue` | `notify` `tagged` `inert` `inline` | `notify` | What tells the reviewer the description row is read-only. |
| `--select` | `long` `modified` `read` `executed` | family-specific | Which row parks the cursor and fills the detail pane. |

Passing any knob flag switches from family rendering to a single tuned frame.

## What is real, and what is cloned

**Real, imported from the shipping adapter:** `ActionTree`, `TUI_CSS`, `PANEL_INSET`, `DetailItem`, `ParameterDetail`, `RationaleDetail`, the 65/35 pane split, and genuine `ActionData` objects. Every frame therefore states the actual gutters, the actual pane arithmetic, and the actual row widget.

**Cloned, because the slice's deliverables do not exist yet:**

- `build_row_label()` mirrors `format_node_label()` with `MAX_LABEL_LENGTH` removed (the slice's `[MIGRATE]` step).
- `PrototypeTree.render_label()` mirrors the planned `ActionTree` override.
- `detail_rows()` mirrors `resolve_action_parameters()` with the description re-admitted as the first row.
- `focus_description_row()` emulates the planned router guard: it selects row 0 and calls the shipping `app.notify`.

## Measured geometry (unchanged by this prototype)

| Terminal | Left pane content | Guide cells (depth 2) | Scrollbar reserve | Row budget |
| ---: | ---: | ---: | ---: | ---: |
| 120 | 74 | 4 | 2 | 68 |
| 80 | 48 | 4 | 2 | 42 |
| 60 | 35 | 4 | 2 | 29 |
| 50 | 28 | 4 | 2 | 22 |
| 40 | 22 | 4 | 2 | 16 |

Budget is `content_size.width − max(0, hops_to_root − 1) × guide_depth − scrollbar_cells`. Truncating in `render_label` holds `virtual_size` inside the pane at every width (`72/46/33/26/20`), so no horizontal scrollbar appears in any frame below.

## Verdict 1 — Truncated row legibility: **the mid-word cut ships unchanged**

> Whether a row cut mid-word reads as an intentional truncation rather than a corrupted label, and whether the ellipsis should back off to the last whole word.
> **Sensitivity:** if a mid-word cut reads as broken → back off to the last whole word; if it reads as intentional → the measured budget ships unchanged.

The ellipsis at the pane edge reads as deliberate truncation, and the whole-word back-off is not merely unnecessary — it destroys information. The mid-word cut fills its budget exactly at every width, while the back-off leaves cells unspent *and* collapses a summary to nothing at the narrow width:

```
60 columns, budget 29
mid-word    ├── [✓] EDIT – Short-c… *modified      29/29 cells
whole-word  ├── [✓] EDIT –… *modified              24/29 cells
```

`EDIT – Short-c…` still names the action; `EDIT –…` does not. The same waste shows on the long row (65/68, 39/42, 24/29 cells) and costs a whole word at 80 columns (`...cache adapter…` → `...cache…`).

**Verdict:** mid-word cut, exactly on budget. No word back-off.

## Verdict 2 — Marker versus summary: **the marker must yield, at a per-row floor rather than a width**

> Whether reserving the modified marker's cells leaves a summary still long enough to identify the action.
> **Sensitivity:** if the summary degrades past recognition → the marker drops below a threshold width; if the marker must always show → the summary absorbs the loss.

Reserving the marker is free at 120 and 80 columns and becomes destructive below that:

```
budget 29 (60 cols)  always:  ├── [✓] EDIT – Short-c… *modified
                     dropped: ├── [✓] EDIT – Short-circuit the…
budget 22 (50 cols)  always:  ├── [✓] EDIT – … *modified          ← summary entirely gone
                     dropped: ├── [✓] EDIT – Short-circ…
budget 16 (40 cols)  always:  ├── [✓] E… *modified                ← action type truncated
                     dropped: ├── [✓] EDIT – Shor…
```

At budget 22 the identity prefix (`[✓] EDIT – `, 11 cells) plus the marker (`" *modified"`, 10 cells) consume the budget exactly, so the summary vanishes while the marker survives — the sensitivity's "degrades past recognition" branch, reached decisively. At budget 16 the marker starts eating the *verb*, which is the only thing that says what the action does.

The rule that follows is not a width. `[✓] RESEARCH – ` is 15 cells and `[✓] EDIT – ` is 11, so one constant would misfire across action types, and the guide depth shifts the prefix again on a deeper row. The invariant is "a row always shows something about the action beside its marker":

> **Reserve the marker's cells only while at least one summary character survives beside the whole identity prefix. Otherwise drop the marker and spend its cells on the summary.**

Implemented in `editable_description.py` as `budget − len(" *modified") >= identity_cells + 9`, where `identity_cells` is the painted cell width of everything before the summary (`[✓] CREATE – `, 13 cells). Measured: budget 68 and 42 keep the marker, budget 29 drops it.

A looser floor — reserving against the verb alone, `budget − marker >= type_prefix` — was considered and **never rendered**. At 60 columns it would have kept the marker at exactly budget 29 (`[✓] CREATE – Shor… *modified`). The reviewer accepted the stricter floor by playing the shipped behaviour, so the stricter one ships and the looser one stays an option rather than evidence.

**Verdict:** the marker yields. The slice's unconditional reservation is wrong, and the shipped floor is the identity-prefix form above.

## Verdict 3 — Description row weight: measured key-less, then overturned at the gate

> Whether the description as the first detail row reads as the action's identity rather than as one more parameter above the real ones.
> **Sensitivity:** if it reads as a parameter → the row needs a distinguishing treatment (a separator, a dimmed key, or no key prefix at all); if it reads as identity → the plain first row ships as specified.

The keyed row *is* a parameter row: same `DetailItem`, same bold key, same colon, same selection highlight, immediately above `path:`.

```
120 columns
A parameter   Description: Create the session-scoped web content cache adapter with an
              atomic write and a locked merge so concurrent fetches cannot drop each other's entry
              path:
C dimmed      Description: Create the session-scoped web content cache adapter with an   ← byte-identical to A
              ...
B separator   Create the session-scoped web content cache adapter with an atomic write
              ...
              ────────────────────────                                                    ← 24 cells, pane has 34
              path:
D no key      Create the session-scoped web content cache adapter with an atomic write
              ...
              path:
```

Two of the three named treatments fail on measurement. A dimmed key is a *style*: the painted transcript for C is byte-identical to A, so the distinction exists only for someone watching a colour terminal, and a reviewer reading a transcript or a screenshot sees a parameter. A fixed rule is width-blind: 24 cells in a 34-cell pane looks arbitrary, and at 60 columns it clips to 14 cells inside a 17-cell pane and lands *after* the description, separating nothing.

The key-less line is the one that survives both widths: at 120 it reads as a lead paragraph above `path:`; at 60 it runs into `path:` with no colon and no bold to claim parity.

**Verdict (overturned at the gate):** key-less was the measured reading, but the reviewer's own instruction superseded it — the description ships as an ordinary **keyed** row, **last** in the pane, and **editable**. The measurements above stay valid as a record: a keyed row is indistinguishable from a parameter row when it sits directly above `path:`, which is why the shipped row is distinguished by position and by being editable rather than by its shape.

## Verdict 4 — Read-only affordance: dissolved at the gate

> Whether a notification alone communicates that the description row cannot be edited, or the row must look inert before it is ever selected.
> **Sensitivity:** if a notification suffices → the router guard notifies and nothing else changes; if not → the row gains a static cue and the guard's message is rewritten to match it.

A notification does not suffice. Measured on a selected description row:

- The notice lands in Textual's toast channel: absent from the painted frame, `severity="information"`, `timeout=5` seconds, top-right — while the reviewer's attention is on the right pane where the selected row sits highlighted and looks exactly like an editable parameter.
- The row that refused the edit is indistinguishable from one that would accept it. Nothing persists after five seconds.

Because style is not a cue (verdict 3's drawing shows a dimmed key is byte-identical in text), the cue must be words. Two placements render:

```
120 columns
B tagged key   Description (read-only): Create the session-scoped web content cache adapter
D inline       (read-only) Create the session-scoped web content cache adapter with an

60 columns
B tagged key   Description
               (read-only):
               Create the session-scoped
D inline       (read-only)
               Create the session-scoped

40 columns
B tagged key   Descrip
               tion
               (read-o
               nly):
D inline       (read-o
               nly)
```

The inline form costs **half** the lines of the tagged key at every width (1 vs 2 at 60 columns, 2 vs 4 at 40), because the keyed form spends a row on `Description` before the tag can begin. Below ~50 columns both split mid-word — but so does every token in a 17-cell pane (`Descrip`/`tion:`, `paramet`/`er-sele`/`ction`), which is a property of the 65/35 split, not of the cue.

**Verdict (dissolved at the gate):** the question disappears because the row is editable. The measurements above stay valid as a record of what a read-only row would have cost — a notice lands in a five-second toast absent from the painted pane, a style is not a readable cue, and the inline `(read-only)` tag is the cheapest visible alternative at every width. None of it ships, so there is no read-only row to guard, no router refusal, and no affordance left to answer.

## The two coupled verdicts, and how they dissolved together

Verdict 3 removed the key; verdict 4 required visible words. A key-less row has no key to hang a tag on, so the only combination satisfying both was the inline form — which is why alternative D existed and was rendered at 120, 60 and 40 columns rather than inferred from the other two.

The reviewer's instruction then removed both at once: an **editable** row needs no read-only cue, so verdict 4 has nothing to answer, and "just add entry" asks for an ordinary keyed row, so verdict 3's key-less shape is not what ships. One instruction dissolved a whole class of problem instead of restyling it.

## Reveal verdicts: where the description lives

The reviewer asked for the full description to be readable in the left panel while the cursor rests on a row. Three structural shapes were rendered through `--expansion`, plus horizontal scrolling. One fact constrains all of them:

**A `Tree` node cannot render across multiple lines.** A three-line label yields one line — `_tree_lines` counts one per visible node, the successor's line index is unaffected, and `get_label_width` measures only the first fragment (45 of ~100 cells) — so continuation content is dropped from layout and painting. "Expand in place" is therefore never a label change.

| Shape | Lines at 120/80/60 | Actions visible at 60 | Outcome |
| :--- | :--- | :--- | :--- |
| Child rows under the action | 3 / 4 / 6 | 1 of 4 | Rejected on measurement: pays an extra `guide_depth` on its wrap width (25 cells against the pane's 35), pushes sibling actions off screen, and turns a cursor move into a seven-key walk. |
| Peek strip beneath the tree | 2 / 4 / 5 | 2 of 4 | Rejected by preference: mechanically the cheapest faithful shape — tree rows, cursor and key presses untouched, one line fewer than child rows because it wraps at the pane's real width — and still not wanted. |
| Canvas horizontal scroll | — | 4 | Failed on measurement: `row cells 157` against `virtual 72` with `h-scrollbar False`, so the tail is **silently clipped**. The tree builds its lines before the cursor moves, so widening only for `cursor_node` never reaches `virtual_size`. |
| Marquee inside the row's own budget | 1 | 4 | Built, verified twice, then rejected by preference. |

The marquee's evidence, recorded because it is reproducible: `raw 157` with max offsets 89/115/128 whole-row and 102/128/141 pinned; the pty run shows `[✓] CREATE` at the row's start and `locked merge` painted later, 81,090 bytes, clean `q` exit, no traceback; `virtual` held at 72 against `content` 74 with `hscroll False` at every offset, so the sideways scrollbar was never reachable.

The marquee is **rejected, not failed** — claiming otherwise would be false. Its one sentence of lasting value is a framework fact: only `set_label` repaints an unchanged row; `Tree.refresh_line`, `Tree.refresh_lines` and `Tree.refresh` paint nothing.

## What the plain-text dump cannot show

Load-bearing for verdicts 3 and 4, so stated explicitly: `render_strips()` carries painted text, not style. A dimmed key, a blue `[RUNNING]`, and a status colour all vanish from the dump. Any verdict resting on *colour alone* would be unverifiable here — which is precisely why a style-only read-only cue was rejected rather than accepted.

## What reached the slice

The slice and the reviewer component doc were rewritten from these verdicts:

1. **Edge cases "Modified marker above/below the floor"** — the marker is reserved only while a summary character survives beside the whole identity prefix and dropped below that; measured, painted at 120 and 80 columns and dropped at 60.
2. **Deliverable 3** — the yield rule is recorded beside the budget arithmetic, in the slice and as `marker_reserved_above_floor` in the component doc.
3. **Deliverable 5** — the description is appended as the **last** resolved row, after an executed action's own `status` rows, measured as `['allow_failure', 'background', 'timeout', 'tail', 'description']`.
4. **Deliverable 6** — the edit routes to `action.description`, never `action.params["description"]`, and `handle_revert` restores the mounted text.
5. **Verification step 4** — "the row ends with the modified marker" now states the floor, and a revert step was added beside it.
6. **Harness** — the `app._notifications` assertion is no longer owed: there is no read-only row to refuse. The round trip is asserted instead through the pane's last row and the node's stored label, because a painted row alone cannot distinguish a present marker from a cut one.

## Non-goals

- Below ~50 columns the right pane carries 13–17 content cells and wraps every token; no description-row shape fixes that. These verdicts are width-independent of the pane split.
- The four verdicts say nothing about a row's *colour*; the prototype cannot observe style, and no verdict depends on it.
