# Bug: Transient Waiting Line Survives a Completed Plan Generation
- **Status:** Resolved
- **Milestone:** None
- **Vertical Slice:** None
- **Specs:** None

## Symptoms

In an interactive session the transient wait line is never erased when the wait ends normally. The line
`⠦ (2s) Waiting for Pathfinder to respond...` stays on screen, the cursor is left parked at its end, and the
next write, the plan header `🟢 Remote Image Inspection`, is appended to the same physical line instead of
starting on a clean one. Every turn of the session repeats it, with the elapsed counter restarting each turn
(`2s`, `9s`, `3s`), so each turn opens and closes its own region.

Measured on the reported transcript: turns `[02]`, `[03]`, and `[04]` all end with the spinner text immediately
followed by that turn's plan header on one line.

Minimal reproduction:
1. Run `teddy start` in an attached terminal with a configured model.
2. Send a message whose plan generation takes longer than one refresh interval (0.1 s).
3. Observe the transient line during the wait, then where the plan header lands.

Re-observed after the header-path fix (live `teddy start`, turn `[01]`): the transient line fused with the
validation-failure notice instead — `⠦ (4s) Waiting for Pathfinder to respond...Validation failed... replanning`
on one line. The same class of defect therefore survives at every site that writes while the region still owns
the current row, and the replan path is one such site.

## Context & Scope
### Regressing Delta
`878d58c4 feat(plan-ready): erase the held wait after the header and delegate pre-validated` placed the erase
*after* the header: `SessionOrchestrator.execute` now calls `_print_header_bar(plan, is_session)` and only then
`self._user_interactor.end_waiting()`. That ordering is the defect, and because the erase sits only on the
success path — behind the `isinstance(result, ExecutionReport)` failure guard — a parse or validation failure
never reaches it at all. rich's `Live.stop()` erases with a cursor-relative `restore_cursor()` (`CR + (UP 1,
ERASE 2) * height`), so once a write has advanced the cursor a line past the region, the rewind clears the wrong
rows and the spinner line survives with that write appended to it. The same commit is therefore the regressing
delta for both symptoms: the header fused with the spinner, and the replan notice fused with it. Before that
commit planning closed its own region on return, so no write ever raced an open region. The earlier `52f1b28a`
drawing-surface change and `73992b17` elapsed prefix are incidental: they route the frames to the terminal
behind the mirror and make the per-turn reset visible, but neither moves the erase after the header.

### Environmental Triggers
An attached terminal (both `begin` and `end` return early when `console.is_terminal` is falsy) and session
mode, where one `Tee` mirrors the process streams for the whole turn.

### Ruled Out
- The interrupt path: the prior case files cover teardown on `q`/Ctrl+C, and this symptom reproduces on waits
  that complete normally.
- A leaked region that suppresses the next `begin`: the elapsed counter restarts every turn, and `begin` only
  restarts it after `self._live` has been cleared, so `_teardown`/`_claim_live` ran and `live.stop()` was
  reached on each turn.
- The indicator's wording: irrelevant to line erasure.

## Diagnostic Analysis
### Causal Model
Verified so far:
1. `ConsoleInteractorAdapter.begin_waiting`/`end_waiting` delegate to `ConsoleWaitingIndicator.begin`/`end`.
2. `begin` draws only when `self._console.is_terminal` is truthy, builds one rich `Live` through
   `presentation_console(self._console)` (a second `Console` over `presentation_stream(console.file)`), and
   registers an `atexit` teardown.
3. `end` funnels into `_teardown`, which claims `_live` under a lock and calls `live.stop()`.
4. `Live` is constructed with `transient=True`, `redirect_stdout=False`, `redirect_stderr=False`.
5. rich 15.0.0 hides the erase behind one shape check: `LiveRender.restore_cursor()` returns
   `Control(CARRIAGE_RETURN, (CURSOR_UP 1, ERASE_IN_LINE 2) * height)` when `_shape` is set and an empty
   `Control` when it is `None`, while `LiveRender.__rich_console__` records `_shape` on every render.
6. The erase is therefore emitted after the first frame and is cursor-relative: it rewinds by the region's height
   from wherever the cursor currently sits. `Console.control` writes those codes whenever the console is not a
   dumb terminal.
7. `SessionOrchestrator.execute` prints `_print_header_bar(plan, is_session)` on stdout and only then calls
   `end_waiting()` (commit `878d58c4`). Because the erase rewinds from the *current* cursor and the header write
   has already advanced it one line past the region, the rewind clears the wrong rows and the transient line
   survives with the header appended to it.
8. A screen-level MRE over the real indicator, a real `Tee`, and the real `Live`, fed through a terminal
   emulator, settles it: `erase-only` and `reordered` (erase then header) both end clean, while the production
   order (header then erase) leaves row 0 as `⠹ (0s) Waiting for Pathfinder to respond...🟢 Remote Image
   Inspection` with the first action pushed to row 1.
9. The success-path erase never runs on a failure. On a plan-parse error `_prepare_plan_parsing` returns
   `trigger_replan(...)`, and on a validation error `_handle_logical_validation_errors` does the same; both
   reports short-circuit at the `isinstance(result, ExecutionReport)` guards (lines 342-343 and 379-380) before
   the erase at lines 377-379.
10. `SessionLifecycleManager.trigger_replan`'s first statement writes `Validation failed... replanning`, so on
    either failure branch the notice lands while the region still owns the current row and fuses with the
    spinner by the same cursor-relative mechanism as the header.
11. The same screen harness with a notice arm settles it: `production` (notice then erase) leaves row 0 as
    `⠹ (0s) Waiting for Pathfinder to respond...Validation failed... replanning`, while `erase-first` leaves the
    notice on its own row.

### Discrepancies
- [x] The transient line is erased when the wait completes normally (Resolved: the erase is emitted on every stop
  but is cursor-relative, and the header write runs before it, so the rewind clears the wrong rows).
- [x] The erase reaches the same terminal the frames were drawn on (Resolved: both writes reach the one physical
  screen; on an attached TTY stdout and stderr share the terminal, so the cursor position is shared).
- [x] The erase is computed from the cursor position the region left behind (Resolved: `end_waiting()` runs after
  `_print_header_bar` on stdout, which advances the cursor a line past the region before the rewind).
- [x] The held wait is erased before the replan path writes its first message (Resolved: on a parse or
  validation failure `execute` returns at the `isinstance(result, ExecutionReport)` guard, behind the
  success-path erase, so `trigger_replan` wrote its notice into the still-owned row. The erase now runs at the
  head of `execute`, ahead of every failure and success writer).

### Investigation History
1. Mapped every `begin_waiting`/`end_waiting` call site and read the waiting adapter with `core/utils/io.py`;
   observed that drawing goes through a derived console while `Tee` mirrors the process streams, and that the
   port contract needs no ownership change. Conclusion: the erase path is `live.stop()` on the derived console.
2. Read the two prior case files on this surface (`waiting-indicator-teardown-and-logs.md`,
   `spinner-stops-before-plan-ready.md`); observed that they diagnose label duplication, interrupt-thread
   ownership, log pollution, and the silent gap before the header, and none covers a normal-path erase failure.
   Conclusion: this is a distinct defect requiring its own case file.
3. Observed in the reported transcript that the elapsed counter restarts each turn (`2s` → `9s` → `3s`); since
   `begin` resets it only after `self._live` is cleared, `live.stop()` was reached on every turn and the line
   still survived. Conclusion: the defect lives inside the stop path, not in a leaked region.
4. Read the installed rich 15.0.0 stop/restore source (`LiveRender.restore_cursor`, `LiveRender.__rich_console__`,
   `Console.control`, `Console.clear_live`, `Console.set_live`); observed that `restore_cursor` is gated only on
   `_shape is not None` and otherwise emits `CR + (UP 1, ERASE 2) * height`, that every render records `_shape`,
   and that `Console.control` writes the codes whenever the console is not a dumb terminal. Conclusion: the erase
   is emitted on every stop after the first frame and is cursor-relative, so the open questions are where the
   cursor sits when `stop()` runs and which stream receives the codes.
5. Attempted a screen-level reproduction with `spikes/debug/waiting-indicator-residue/01-header-before-erase-mre.py`,
   driving the real indicator behind a real `Tee`; observed the probe abort with `TypeError: sequence item 0:
   expected str instance, bytes found`, so one writer on this path hands `bytes` to the recording terminal, and a
   companion source dump aborted because `LiveRender.set_shape` does not exist in rich 15.0.0. Conclusion: no
   behavioural evidence yet; the probe must tolerate and report binary writes, and rich internals must be probed
   by name lookup.
6. Read the installed rich `Live.stop` source by name lookup; observed that `stop()` ends with
   `self.console.control(self._live_render.restore_cursor())` and that `restore_cursor()` emits
   `CR + (UP 1, ERASE 2) * height` from the *current* cursor, so the erase is correct only if nothing moved the
   cursor since the last frame. Conclusion: erasing after any other write clears the wrong rows.
7. Built `spikes/debug/waiting-indicator-residue/02-header-before-erase-screen-mre.py`, driving the real
   `WaitingIndicator`, the real `create_live`, and a real `Tee` over one shared recording terminal, then fed the
   bytes through `pyte`. Observed: `erase-only` clean; `production` leaves
   `⠹ (0s) Waiting for Pathfinder to respond...🟢 Remote Image Inspection` on row 0 with the action on row 1;
   `reordered` (erase then header) leaves the header on row 0 and the action on row 1. Conclusion: the ordering
   is the root cause, and erasing before the header — the `reordered` arm — fixes it.
8. Applied the swap in `SessionOrchestrator.execute` and extended
   `tests/suites/acceptance/test_plan_ready_wait.py` to record the header and assert `end < header`; observed
   the three wait/orchestrator suites pass (44 passed) and the full suite pass (3393 passed, 5 skipped).
   Conclusion: the fix is directly resolved in production code and pinned by a regression test.
9. Audited the second header writer, `session_lifecycle_manager.py:468` (`_print_header_bar(plan, True)`), for
   the Impact Audit. Observed that it sits in `_consume_awaiting_reply`'s pipeline re-print branch, which
   returns before any `trigger_new_plan` call, and that `begin_waiting` has no caller anywhere in that file
   (only the `except BaseException:` safety-net `end_waiting()` at line 758). Conclusion: the MESSAGE path opens
   no wait region, so that header cannot outrun an erase and needs no change; the plan-path fix is complete. The
   safety-net comment was corrected from "after the header" to "ahead of the header" to match the fixed order.
10. Re-ran the reported scenario live (`teddy start`, one message) after the header-path fix landed; observed
    turn `[01]` end with `⠦ (4s) Waiting for Pathfinder to respond...Validation failed... replanning` on one
    line, so the plan never reached the header. Conclusion: the header write is no longer the first write after
    generation on this turn — the validation-failure notice is — and that notice fuses with the still-drawn
    transient row. Locating the caller of `trigger_replan` and any erase that precedes its notice.
11. Dumped the `execute` head and the three failure handlers; observed the plan returned from
    `_prepare_plan_parsing` or `_validate_plan_with_context` short-circuits at the `isinstance` guards before the
    success-path erase, that `_prepare_plan_parsing` and `_handle_logical_validation_errors` both funnel into
    `trigger_replan`, and that `_parse_and_handle_structural_errors` has no caller. Conclusion: one erase before
    parse would cover every failure and the success header.
12. Built `spikes/debug/waiting-indicator-residue/06-replan-notice-before-erase-mre.py` on the same
    real-indicator/real-`Tee`/real-`Live` harness with a notice arm; observed `production` (notice then erase)
    fuse row 0 as `⠹ (0s) Waiting for Pathfinder to respond...Validation failed... replanning`, and
    `erase-first` clean. Conclusion: the replan notice fuses by the same cursor-relative mechanism; erasing
    first fixes it.
13. Read `session_replanner.trigger_replan_turn`, `session_planner.trigger_new_plan`, and
    `planning_service._close_wait`; observed the replan generation calls `generate_plan(user_message=None,
    turn_dir=...)` without `hold_wait`, so `_close_wait` ends its own region. Conclusion: erasing at `execute`
    entry leaves no reopened region behind.
14. Applied the single erase at the head of `execute` (line 336), collapsed the pre-header erase to a bare
    `_print_header_bar` (line 386), and corrected the lifecycle-manager safety-net comment; observed the full
    suite green (3393 passed, 5 skipped). Conclusion: the fix is directly resolved and covers both the success
    header and the failure notices.
15. Added `test_end_waiting_closes_the_region_before_the_replan_notice`, asserting the recorded order
    `["end", "replan"]`; observed it pass and the full suite green (3394 passed, 5 skipped). Conclusion: the
    failure-path ordering is pinned permanently.

## Solution
### Root Cause
The transient line is erased *after* the first write that follows a completed generation, and on a failure it
is never erased at all. `SessionOrchestrator.execute` (commit `878d58c4`) placed `end_waiting()` behind the
`isinstance(result, ExecutionReport)` failure guards and ahead of `_print_header_bar`, so two writers race the
still-open region: the plan header on success, and `SessionLifecycleManager.trigger_replan`'s
`Validation failed... replanning` notice on a parse or validation failure. rich erases with a cursor-relative
control derived from the region's recorded shape, so once a writer has advanced the cursor a line past the
region, `Live.stop()` rewinds to the wrong rows and the spinner line survives with that write appended to it.
The fix is a single erase at the head of `execute`, ahead of `_prepare_plan_parsing`, so the region is closed
before any post-generation write — the success header and both failure notices — reaches the terminal.

Fix state: directly resolved in production code. `SessionOrchestrator.execute` now calls
`self._user_interactor.end_waiting()` once, inside the session-only branch at the top of the method, and the
pre-header erase is collapsed to a bare `_print_header_bar(plan, is_session)`. The acceptance test
(`tests/suites/acceptance/test_plan_ready_wait.py`) still records the header through a wrapper around the real
printer and asserts `end < header` with a single `end_waiting` call, and the reproduction unit test
(`tests/suites/unit/core/services/test_session_orchestrator.py::test_end_waiting_closes_the_region_before_the_replan_notice`)
asserts the failure path records `["end", "replan"]`. The screen-level probes that reproduced both fusions were
deleted once these permanent tests landed, per the project archiving policy. The full suite passes (3394
passed, 5 skipped).

### Affected Components
- `src/teddy_executor/core/services/session_orchestrator.py`: the single `self._user_interactor.end_waiting()`
  now runs at the head of `execute` inside the `if is_session:` branch (line 336), ahead of
  `_prepare_plan_parsing`, and the pre-header erase is collapsed to a bare `_print_header_bar(plan, is_session)`
  (line 386); the comment states why the erase must precede every write.
- `tests/suites/acceptance/test_plan_ready_wait.py`: keeps pinning the success path — the header is recorded
  through a wrapper and `end < header` holds with exactly one `end_waiting` call, plus the `🟢`/title output.
- `tests/suites/unit/core/services/test_session_orchestrator.py`: adds
  `test_end_waiting_closes_the_region_before_the_replan_notice`, which drives the validation-failure branch and
  asserts the recorded order `["end", "replan"]`, pinning the failure path the live report exercised.
- Upstream callers unaffected: `end_waiting()` is idempotent and a no-op when no region is held, and the erase
  lives inside the session-only branch, so the non-session path is unchanged.
- MESSAGE path audited and unaffected: `_consume_awaiting_reply` prints `_print_header_bar(plan, True)` only on
  the pipeline re-print branch, which returns before any `trigger_new_plan`; `begin_waiting` has no caller in
  `session_lifecycle_manager.py`, so that header cannot outrun a region that was never opened.
- `src/teddy_executor/core/services/session_lifecycle_manager.py`: comment-only correction; the
  `except BaseException:` safety-net comment now states the erase happens "at the start of execute".
