# Bug: Waiting Indicator Line Accumulates After Terminal Narrowing Wraps It
- **Status:** Resolved
- **Milestone:** None
- **Vertical Slice:** None
- **Specs:** None

## Symptoms
In an interactive session, narrowing the terminal so the transient waiting line exceeds the new width makes the spinner frames stop overwriting in place and instead accumulate down the screen. Expected: the wrapped line is erased and redrawn in place regardless of how many physical rows it occupies. Actual: each refresh leaves the previous leading row behind and paints the next frame one row lower, producing a staircase of short fragments (`⠙ (1s) Waiting for Pathfinde`, `⠹ (1s) Waiting for Pathfinde`, ...).

Minimal reproduction:
1. Run `teddy start` in an attached terminal with a configured model (session mode with the `Tee` log mirror active).
2. Start a wait whose line fits one row at the current width.
3. Narrow the terminal below the line length while the wait is active, so the spinner line wraps to two physical rows.
4. Observe the frames stacking downward instead of being erased and redrawn.

## Context & Scope
### Regressing Delta
`52f1b28a fix(waiting-teardown): draw the transient line on the terminal behind the log mirror` introduced `presentation_console`, returning `Console(file=terminal, width=console.width, height=console.height)`. The explicit width/height pin the derived console's geometry to the size snapshotted when the wait region opens. After the terminal narrows mid-wait, `LiveRender.__rich_console__` still computes `_shape` at the stale width (height 1), while the physical terminal wraps the text onto two rows, so `position_cursor`/`restore_cursor` erase only the stale row and each refresh pushes the frame down. Before that commit the region drew on the injected console, whose width/height are dynamic (`_width is None`, `_height is None`) and track the terminal.

### Environmental Triggers
- Attached TTY (`console.is_terminal` truthy); otherwise `begin` returns early.
- Session mode with the `Tee` log mirror active, so `presentation_console` takes the derived-console branch; an unmirrored console is returned unchanged.
- Terminal resized narrower after the derived console snapshotted `console.width` and `console.height`.

### Ruled Out
- Prior waiting-indicator fixes (`waiting-indicator-line-not-erased.md`, `waiting-indicator-teardown-and-logs.md`): they cover erase ordering relative to header/replan writes, teardown threads, log pollution, and wording; none changes wrap geometry.
- `LiveRender`'s erase logic itself: rich 15.0.0 already records a wrapped shape (`Segment.get_shape(lines)`) and `position_cursor`/`restore_cursor` iterate `height - 1`/`height` cursor-up + erase pairs, so a wrapped frame is erasable when the render width matches the physical terminal.
- Log pollution: the derived console correctly bypasses the mirror; the defect is the pinned geometry on that derived console.

## Diagnostic Analysis
### Causal Model
Verified so far:
1. `WaitingIndicator._open_region` calls the live factory with `presentation_console(self._console)`.
2. For a mirrored stderr (session `Tee`), `presentation_console` unwraps the `_TeeWriter` and returns `Console(file=terminal, width=console.width, height=console.height)`.
3. rich's `Console.__init__` stores `width`/`height` in `_width`/`_height`; `Console.size` returns those pinned dimensions whenever both are set.
4. `LiveRender.__rich_console__` renders with `console.render_lines(renderable, options, ...)` using the console's option width, then records `shape = Segment.get_shape(lines)`; `_shape[1]` is the row count rich believes the frame occupies.
5. `LiveRender.position_cursor` emits `CR + ERASE_IN_LINE(2) + (UP 1, ERASE_IN_LINE 2) * (height - 1)`; `restore_cursor` emits `CR + (UP 1, ERASE_IN_LINE 2) * height` (after `Live.stop` appends a line).
6. At width 80 the frame is one row (`height=1`); when the physical terminal narrows to ~28 columns after the wait opened, the derived console still reports width 80, so it keeps computing `height=1`, while the terminal wraps the ~45-char frame onto two physical rows.
7. Each refresh therefore erases only the row under the cursor and redraws the frame starting there; the leading wrapped row from the previous frame survives above, producing the observed staircase of fragments.
8. Screen-level MRE (`spikes/debug/waiting-indicator-wrap-resize/01-wrap-resize-mre.py`, pyte with tty ONLCR translation): the production arm ended at `_shape=(43, 1)` with 8 active `Waiting for` rows (staircase) and 9 settled rows; the unpinned replica (`Console(file=terminal)`) ended at `_shape=(24, 2)`, one active phrase row plus its wrapped remainder, and zero settled rows — `VERDICT: REPRODUCED`.
9. rich 15.0.0 `Console.size` never probes `self.file.fileno()` — it reads `_STD_STREAMS` and live `COLUMNS`/`LINES` — so the teardown slice's `fileno` objection to an unpinned derived console does not apply.

### Discrepancies
- [x] Expected the wrapped transient line to redraw in place after narrowing; observed the frames stack downward. (Resolved: `presentation_console` pinned the derived console's `width`/`height` at region-open time, so rich kept erasing one stale row while the terminal wrapped onto two; removing the pin restores single-frame redraw and clean teardown.)

### Investigation History
1. Located `WaitingIndicator` (`adapters/outbound/console_waiting_indicator.py`) and read its unit/live tests, component doc, and prior case files on erase ordering/teardown/log pollution; observed the line is drawn by rich `Live` through `presentation_console`, and the prior fixes covered erase ordering/thread/log pollution rather than wrapping. Conclusion: this is a distinct defect around the derived console's geometry.
2. Read rich 15.0.0 `live_render.py` and `live.py` from the venv; observed `_shape` is computed per render from `render_lines` and drives cursor-up counts, while `Live.stop` finishes with `console.control(self._live_render.restore_cursor())`. Conclusion: rich is wrap-aware as long as the width it renders with matches the physical terminal.
3. Inspected `Console.size` and `git log -S "width=console.width"`; observed commit `52f1b28a` added `presentation_console` pinning `width=console.width, height=console.height`, which freezes geometry at region-open time. Conclusion: the pinned derived console is the regressing delta and primary causal suspect; next, build a screen-level MRE with a width change after the wait opens.
4. Probed pyte LF vs CRLF handling and rich's raw frame bytes; observed pyte leaves the column on bare LF while rich emits bare LFs between wrapped lines, so the first MRE run was inconclusive. Conclusion: the emulator needed tty ONLCR translation (`\n` → `\r\n`).
5. Re-ran the screen-level MRE with ONLCR emulation against production and an unpinned replica; observed production stacking 8 frames at `_shape=(43, 1)` while the replica held one wrapped frame at `_shape=(24, 2)` and cleared on `end()`. Conclusion: root cause confirmed as geometry pinning in `presentation_console`; fix proven in the sandbox replica.
6. Applied the unpinned `Console(file=terminal)` directly in `console_waiting_indicator.py`, added the deterministic regression test `test_the_derived_console_follows_a_mid_wait_narrowing`, updated the `presentation_console` postcondition in the component doc, and ran `make test` green. Conclusion: fix resolved in production code; ready for alignment.

## Solution
### Root Cause
`presentation_console` pinned the derived drawing console's geometry (`width=console.width, height=console.height`) at region-open time. After a mid-wait narrowing the derived console kept rendering at its stale width, so `LiveRender._shape` stayed 1 row while the physical terminal wrapped the line onto 2 rows; `position_cursor`/`restore_cursor` erased only 1 row per refresh, leaving each frame's leading row behind as a staircase. The pin was added to avoid a presumed `fileno` probe that rich 15.0.0 no longer performs. The fix was proven in the sandbox replica (`spikes/debug/waiting-indicator-wrap-resize/replica_console_waiting_indicator.py`) and then applied directly to production code: building `Console(file=terminal)` without pinned dimensions makes the derived console's width track the live terminal on every refresh, keeps a single wrapped frame, and clears cleanly on `end()`.

### Affected Components
- `presentation_console` / `WaitingIndicator` (`src/teddy_executor/adapters/outbound/console_waiting_indicator.py`): removed the explicit `width`/`height` on the derived console (`Console(file=terminal)`).
- `docs/architecture/adapters/outbound/console_waiting_indicator.md`: updated the `presentation_console` postcondition to state the derived console follows the live terminal.
- `tests/suites/unit/adapters/outbound/test_console_waiting_indicator.py`: added `test_the_derived_console_follows_a_mid_wait_narrowing` proving the derived console tracks a mid-wait narrowing instead of the injected snapshot.
