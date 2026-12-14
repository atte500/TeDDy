# Bug: Retry Notice Fuses With the Transient Waiting Line
- **Status:** Resolved
- **Milestone:** None
- **Vertical Slice:** [waiting-suspend](../slices/adhoc/waiting-suspend.md)
- **Specs:** None

## Symptoms

While a plan is generated, an empty model response triggers a retry. The retry notice is written onto the physical
line the transient waiting region owns, so the notice and the spinner share one line:

> ⠧ (6s) Waiting for Pathfinder to respond...Empty response received (Attempt 1/3). Retrying...
> ⠸ (1m0s) Waiting for Pathfinder to respond...

Expected: the transient line is erased first, the notice occupies a line of its own, and the transient line
resumes beneath it with the elapsed count continuing, because one wait spans every attempt.

Minimal reproduction:
1. Run `teddy start` in an attached terminal with a configured model.
2. Send a message whose completion returns empty content once, so the planning retry loop emits its notice while
   the transient region is open.

## Context & Scope
### Regressing Delta
Two commits, in this order, verified with `git merge-base --is-ancestor`:

1. `af9902e2 feat(waiting-feedback): bracket the model call with one wait region and prune the unused guard
   seam` opened one wait across the whole retry loop. `_perform_generation_with_retry` calls
   `begin_waiting(...)` before the `for attempt` loop and `_close_wait` in that loop's `finally`, so the
   empty-response notice at `planning_service.py:329` is now printed while the region is open.
2. `52f1b28a fix(waiting-teardown): draw the transient line on the terminal behind the log mirror` moved the
   drawing surface to `presentation_console(self._console)`, a second `Console` over the stream behind the
   `Tee`. rich coordinates a durable write with a region only through the render hook pushed on the console
   that prints, so this move removed the last mechanism that could have erased the region before the notice.

`af9902e2` is an ancestor of `52f1b28a`, so the wait bracket came first and the drawing move completed the
collision. Neither commit is wrong on its own: the bracket is what keeps one elapsed anchor across retries, and
the drawing move is what keeps the transient frames out of `history.log`. The defect is the seam between them.

### Environmental Triggers
An attached terminal: both `begin` and `end` return early when the injected console reports `is_terminal` falsy.
A session run additionally mirrors the process streams with `Tee` for the whole turn, and the indicator draws on
the terminal behind that mirror.

### Ruled Out
- The notice wording: the text is an opaque string rendered by the interactor, so no phrasing causes the
  collision.
- A leaked region: the reported elapsed counter continues across the retry (`6s` to `1m0s`), so one region spans
  every attempt rather than a second region opening.

## Diagnostic Analysis
### Causal Model
Verified so far:
1. `src/teddy_executor/core/services/planning_service.py:329` is the only production emitter of
   `Empty response received (Attempt N/M). Retrying...`, and it prints through `IUserInteractor.display_message`.
2. `_perform_generation_with_retry` calls `interactor.begin_waiting(...)` once before the retry loop and
   `_close_wait` in the loop's `finally`, so the region is open when the notice is printed.
3. `ConsoleInteractorAdapter.begin_waiting` delegates to `WaitingIndicator.begin`, which draws on
   `presentation_console(self._console)` — a second `Console` instance whenever the interactor console's file is
   mirrored.
4. `ConsoleInteractorAdapter.display_message` calls `self._console.print(message)` on the injected console, while
   the open region is held by that derived console. rich coordinates a durable write with a region only through
   the `Live` registered on the console that prints (`Console._live` is per-instance state), so a print on the
   injected console never consults the region.
5. `Live.stop` erases with a cursor-relative control: `LiveRender.restore_cursor()` emits `CR` then
   `(CURSOR_UP 1, ERASE_IN_LINE 2) * height` from wherever the cursor currently sits. A write that stays on the
   region's own row is therefore erased cleanly, while a write that runs past that row makes the rewind clear the
   wrong rows.
6. `ConsoleInteractorAdapter.display_message` performs no region coordination: it calls only
   `self._console.print(message)`, and `Console.print` consults only the render hooks that console carries.
   `Live.stop` pops its hook from the console it was started on (`self.console.pop_render_hook()`), and since
   `52f1b28a` that is the derived presentation console, so the printing console sees no region at all. The
   adapter's entire indicator surface is `begin_waiting`/`end_waiting`, so the write path cannot erase first.
7. A screen-level MRE drives the real indicator, the real rich `Live`, and a real `Tee` over one recording
   terminal and reads the physical screen through a minimal ANSI emulator
   (`spikes/debug/retry-notice-fuses-with-waiting-line/screen_mre.py`). At widths 80 and 200 the control arms
   hold — `notice-only` leaves one clean row, `erase-only` leaves the screen empty — the production order fuses
   the notice into the region's row and that fused row survives `end`, and a suspend/resume bracket around the
   notice leaves the notice alone on its row with the resumed frame reading `(12s)`.
8. The two commits each contribute one condition: `af9902e2` supplies an open region at notice time, `52f1b28a`
   supplies a printing console that never consults it. `git merge-base --is-ancestor` places `af9902e2` first,
   so the collision was completed by the drawing move, not by the bracket.

### Discrepancies
- [x] The transient line should be erased before the retry notice is written; observed on one line instead.
  (Resolved: the notice prints on the interactor console, which holds no region, so nothing erases the open row
  before the write. The MRE shows row 0 as `⠹ (6s) Waiting for Pathfinder to respond...Empty response received
  (Attempt 1/3.` with the rest wrapped below and the next frame drawn beneath it.)
- [x] Which console instance receives the notice, and does rich coordinate a durable write with a `Live` held by
  a different console instance? (Resolved: the notice prints on the interactor console, the region is held by a
  derived console, and rich coordinates only through the render hook pushed on the console that prints, so the
  notice never consults the region.)
- [x] `pyte` is not installed, so the screen-level reproduction cannot use it. (Resolved: the probe carries a
  minimal ANSI emulator whose two control arms behave as their names promise — `notice-only` leaves one clean
  row, `erase-only` leaves the screen empty — before the production arm is read.)
- [x] On a narrow terminal the notice auto-wraps past the region's row, so the next cursor-relative rewind clears
  only the last wrapped row and strands the fused partial line in scrollback; on a wide terminal the same write
  is erased outright and the notice is lost. (Resolved: one cause, and both widths fuse. At width 80 the notice
  wraps onto row 1 and the fused partial line on row 0 survives `end`; at width 200 the whole notice fits on the
  region's row and that fused row also survives `end`, because a transient `Live` erases relative to a cursor the
  notice moved. Neither width is a separate defect.)

### Investigation History
1. Grepped the retry notice text; observed one production emitter at
   `src/teddy_executor/core/services/planning_service.py:329` and one prototype copy under `spikes/`.
   Conclusion: the durable writer is `IUserInteractor.display_message` inside the retry loop.
2. Read `planning_service._perform_generation_with_retry` and `console_waiting_indicator.py`; observed one wait
   opened before the loop and erased in its `finally`, and a region built on a derived console. Conclusion: the
   notice is written while the region is open, on a console other than the region's own.
3. Read the two prior waiting-indicator case files; observed that they diagnose the duplicated label, the
   interrupt teardown, log pollution, and the header/replan erase ordering, and that none covers a durable write
   emitted from inside an open wait. Conclusion: this is a distinct defect requiring its own case file.
4. Read `ConsoleInteractorAdapter.display_message`; observed a bare `self._console.print(message)` and only two
   indicator operations anywhere in the adapter. Conclusion: the durable write path has no way to erase the open
   region first.
5. Read rich's `Console.print`, `Console.set_live`, `Console.clear_live`, and `Live.process_renderables`;
   observed that a print applies only the render hooks held by the printing console and that a region pushes its
   hook through its own console. Conclusion: two `Console` instances mean zero coordination — the notice cannot
   disturb the region, and the region cannot make room for the notice.
6. Read `_TeeWriter` and `presentation_stream`; observed the mirror delegates `isatty` to the original stream and
   that the unwrap returns the terminal behind it. Conclusion: a recording terminal placed under `sys.stderr`
   before `Tee` is entered lets the whole path be driven end to end while the notice keeps reaching the log.
7. Attempted a screen-level probe with `pyte`; observed `ModuleNotFoundError`, so the probe carries its own
   minimal ANSI emulator with `notice-only` and `erase-only` control arms. Conclusion: the emulator must be
   validated by arms whose outcome is already known before the production arm is trusted.
8. Ran `spikes/debug/retry-notice-fuses-with-waiting-line/screen_mre.py` at widths 80 and 200 over the real
   indicator, the real `Live`, and a real `Tee`; observed the controls hold, `production` fuse the notice into
   the region's row at both widths with the fused row surviving `end`, and `suspend` leave the notice alone on
   its row with the resumed frame reading `(12s)`. Conclusion: the cause and the fix shape are both proven in
   the sandbox.
9. Settled the commit order with `git merge-base --is-ancestor`; observed `af9902e2` (one wait across the retry
   loop) is an ancestor of `52f1b28a` (drawing on the terminal behind the mirror). Conclusion: the bracket came
   first; the drawing move completed the collision by severing the only coordination rich performs.
10. Audited the protocol surface; observed `WaitingIndicator` is the only production implementer of
    `IWaitingIndicator`, `create_indicator` is the single bind site, and the only hand-written double is
    `RecordingIndicator` in `tests/suites/unit/adapters/outbound/test_console_interactor_waiting.py`.
    Conclusion: widening the protocol with `suspend`/`resume` is a non-breaking extension whose migration list is
    that one double.

## Solution
### Root Cause
A durable write can land while the transient waiting region is open, and nothing on the write path owns the
region. `PlanningService._perform_generation_with_retry` opens one wait before the retry loop and closes it in
the loop's `finally` (commit `af9902e2`), so the empty-response notice at `planning_service.py:329` prints
through `IUserInteractor.display_message` while the region is still drawn. `ConsoleInteractorAdapter` holds the
indicator, but `display_message` only calls `self._console.print(message)` — and that console holds no region:
since `52f1b28a` the region draws on `presentation_console(self._console)`, a second `Console` over the stream
behind the session `Tee`. rich coordinates a durable write with a region only through the render hook pushed on
the console that prints, so the notice is written straight into the row the region owns. rich then erases with a
cursor-relative control derived from the region's recorded shape, so once the notice has moved the cursor the
rewind clears the wrong rows and the fused line survives in scrollback.

The fix is an erase-then-redraw bracket around the durable write: `IWaitingIndicator` gains `suspend`/`resume`,
`suspend` claims and stops the open region without touching `_started_at`, `display_message` prints inside
`try: suspend -> print -> finally: resume`, and `resume` redraws from the stored label and the original anchor.
A plain `end()`/`begin()` pair cannot work because `begin` re-anchors `_started_at`, which would restart the
elapsed field the reported transcript shows continuing (`6s` to `1m0s`). Drawing the region back on the
interactor console cannot work either: that is exactly what `52f1b28a` removed to keep the transient frames out
of `history.log`, and the notice must still reach that log.

Fix state: applied. The Developer landed the bracket across the slice
[waiting-suspend](../slices/adhoc/waiting-suspend.md): `IWaitingIndicator` and `WaitingIndicator` gained
`suspend`/`resume` (with the extracted `_open_region` and the shared `_release`), and
`ConsoleInteractorAdapter.display_message` brackets its print with `suspend` → print → `finally: resume`.
The sandbox replica under `spikes/debug/retry-notice-fuses-with-waiting-line/` proved the mechanism and is
retired now that the production code and its tests have landed.

### Affected Components
- `src/teddy_executor/adapters/outbound/console_waiting_indicator.py`: add `suspend`/`resume` to
  `IWaitingIndicator` and `WaitingIndicator`; extract the region-opening body `begin` inlines into
  `_open_region` so `resume` reuses it instead of duplicating it; `end` must clear the suspended flag so an
  interrupt during a notice cannot let a later `resume` reopen a region after the wait ended.
- `src/teddy_executor/adapters/outbound/console_interactor.py`: `display_message` brackets its print —
  `suspend`, print, `resume` in a `finally` — so every durable write, not just the retry notice, gets a clean
  line. Both operations are no-ops when no region is open, so a write outside a wait stays byte-identical.
- `tests/suites/unit/adapters/outbound/test_console_interactor_waiting.py`: `RecordingIndicator` implements only
  `begin`/`end` and must gain `suspend`/`resume`; add a case pinning the bracket order around the print.
- `tests/suites/unit/adapters/outbound/test_console_waiting_indicator.py`: add `suspend`/`resume` cases over the
  existing `RecordingLive`/`RecordingExitHooks`/`ControllableClock` doubles — suspend stops the region once and
  releases the hook, resume redraws with the original anchor, `end` while suspended does not reopen the region,
  and a suspended region stops exactly once.
- Downstream contract: `WaitingIndicator` is the only production implementer of `IWaitingIndicator` and
  `create_indicator` is the single bind site, so widening the protocol is a non-breaking extension; the
  integration suites build the real indicator through `create_indicator` and need no change.
- `src/teddy_executor/core/services/planning_service.py`: no change. One wait spanning the retry loop is intended
  and pinned by `test_a_retry_stays_inside_one_wait`; the notice must coexist with an open region, not cancel it.
