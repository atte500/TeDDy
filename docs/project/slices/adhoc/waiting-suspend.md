# Slice: Suspend/Resume the Waiting Region Around Durable Writes
- **Status:** Completed
- **Milestone:** None
- **Depends On:** None
- **Specs:** None
- **Prototype:** None — retired; the sandbox replica and screen MRE landed as production code and its tests.
- **Component Docs:** [WaitingIndicator](../../architecture/adapters/outbound/console_waiting_indicator.md), [ConsoleInteractor](../../architecture/adapters/outbound/console_interactor.md)
- **Scope Slug:** `waiting-suspend`

## Goal
Keep the transient waiting line from fusing with a durable message by erasing the region before the write and redrawing it afterwards. The delay reported to the user must keep counting from the same anchor across the write, and the transient frames must stay out of `history.log`.

## Context
The regressing transcript `⠧ (6s) Waiting for Pathfinder to respond...Empty response received (Attempt 1/3). Retrying...` shows the empty-response retry notice written into the row the transient region owns, with the fused text stranded in scrollback. The case file `docs/project/debugging/retry-notice-fuses-with-waiting-line.md` diagnoses one cause and proves one fix shape in a sandbox replica.

- `IWaitingIndicator` (`console_waiting_indicator.py`): the waiting surface the interactor delegates to; today only `begin(message)` and `end()`. `WaitingIndicator` is its only production implementer and `create_indicator` its only bind site.
- `WaitingIndicator.begin`: sets `_message`, guards on `_live is not None`, resets `_frame` and `_started_at`, then inlines the region-opening body (factory over `presentation_console(self._console)`, register `_teardown_hook`, `live.start()`), rolling back on failure.
- `WaitingIndicator._teardown`: claims the region under `_lock`, unregisters the exit hook, and `live.stop()`s inside a display-only `try`.
- `ConsoleInteractorAdapter.display_message`: a bare `self._console.print(message)`; the region is held by the derived presentation console, so rich's render hook never sees the write — the notice lands in the region's row.
- `rich.live.Live`: erases with a cursor-relative control derived from the region's recorded shape, so a write that moves the cursor makes the rewind clear the wrong rows and the fused line survives.
- `RecordingIndicator` (`tests/suites/unit/adapters/outbound/test_console_interactor_waiting.py`): the only hand-written double; implements `begin`/`end` and must gain `suspend`/`resume`.
- `PlanningService._perform_generation_with_retry`: opens one wait before the retry loop and closes it in the loop's `finally`; pinned by `test_a_retry_stays_inside_one_wait`. It does not change — the notice must coexist with an open region, not cancel it.

## Scenarios
> As a user waiting on a model call that retries, I want a durable message to print on its own line so the terminal stays readable and the wait keeps its elapsed count.

```gherkin
Given an attached terminal with an open waiting region
When a durable message is written during the wait
Then the region is erased before the message prints
And the message occupies a line of its own
And the region redraws beneath it with the elapsed anchor unchanged
```

## Edge Cases
- **No open region:** If `display_message` writes while no region is open, then `suspend`/`resume` are no-ops and the output is byte-identical to a bare print, because the bracket must not disturb a run without a wait.
- **Redirected console:** If the injected console reports `is_terminal` falsy, then no region ever opens and `suspend`/`resume` change nothing, because the animation is terminal-only presentation.
- **Anchor preserved:** If `resume` redraws after a `suspend`, then the elapsed field continues from the original `_started_at` (e.g. `(12s)`, not `(0s)`), because one wait spans every attempt.
- **End while suspended:** If `end` is called while the region is suspended, then it does not reopen the region, because the wait has ended.
- **Stopped exactly once:** If a region is suspended then ended (or its exit hook fires), then `live.stop()` runs exactly once, because double-stopping a closed region is a defect.
- **Suspend with no region:** If `suspend` is called with no open region, then it returns without setting the suspended flag, because a later `resume` must not open a region that never existed.
- **Nested begin while suspended:** If `begin` is called while suspended, then the suspended flag is cleared and a fresh region opens, because a new wait supersedes the interrupted one.
- **Exit hook during suspend:** If the process exits while the notice is being written, then no region is left to stop, because `suspend` already claimed and unregistered it.

## Key Unknowns
None. The case file resolves the cause, the fix shape, and the blast radius; the sandbox replica proves the mechanism.

## Impact
1. `[EXTEND]` `IWaitingIndicator` (`console_waiting_indicator.py`) — add `suspend()` and `resume()` signatures alongside `begin`/`end`.
2. `[EXTEND]` `WaitingIndicator` — implement `suspend`/`resume`, extract the region-opening body of `begin` into `_open_region` so `resume` reuses it, and clear the suspended flag in `end`. Extract the shared claim→unregister→stop tail into one helper so `_teardown` and `suspend` do not duplicate it.
3. `[MIGRATE]` `ConsoleInteractorAdapter.display_message` (`console_interactor.py`) — bracket the print: `suspend`, print, `resume` in a `finally`, so every durable write during a wait gets a clean line.
4. `[MIGRATE]` `RecordingIndicator` (`test_console_interactor_waiting.py`) — implement `suspend`/`resume` recording; add a case pinning the bracket order around the print.
5. Downstream: `WaitingIndicator` remains the only implementer and `create_indicator` the single bind site, so widening the protocol is a non-breaking extension; the integration suite `test_console_waiting_indicator_live.py` and `planning_service.py` need no change.

## Deliverables
- [x] **Interface** — Widen `IWaitingIndicator` with `suspend`/`resume` signatures and add a contract test asserting the protocol exposes `begin`, `end`, `suspend`, `resume`.
- [x] **Adapter** — Implement `WaitingIndicator.suspend`/`resume`, extract `_open_region` and the shared release tail, clear the suspended flag in `end`; cover the suspended/redraw/stopped-once edge cases with unit tests over the existing recording doubles.
- [x] **Migration** — Bracket `ConsoleInteractorAdapter.display_message` with `suspend` → print → `finally: resume`, update `RecordingIndicator` to record both operations, and add a case pinning the bracket order.

## Implementation Notes
- **Interface:** `IWaitingIndicator` now declares `suspend`/`resume` beside `begin`/`end`, documented as the bracket around a durable write. The widening is additive and structural only; `WaitingIndicator` gains the real implementations in the next deliverable, so the planning service, `create_indicator`, and every caller stay untouched this turn. The contract test `test_console_waiting_indicator_contract.py` pins the four-operation surface and the no-argument shape of both new operations; its parameter assertion reads `["self"]` because `inspect.signature` on a class-level function includes the implicit receiver, matching the convention in `test_user_interactor_contract.py`.
- **Adapter:** `WaitingIndicator` gained `_suspended`, `suspend`, and `resume`. `begin` keeps the anchor/`_frame` reset and the `is_terminal`/`_live` guards, then delegates the actual region opening to `_open_region` so `resume` reuses one body instead of duplicating it. `suspend` calls the new `_release` helper and sets the flag only when a region was actually open, so a no-region suspend is a genuine no-op; `resume` redraws from the untouched `_started_at` and current `_message`. `end` clears `_suspended` *before* its `_live is None` early return, so a wait closed while suspended leaves nothing for a later `resume` to reopen. The shared claim→unregister→stop tail now lives once in `_release`, which both `_teardown` (the exit hook) and `suspend` call; `_release` returns the region so `suspend` can tell an erase from a no-op. Six unit cases pin the edge cases: the region is stopped once with its hook released, `resume` keeps the `(12s)` anchor rather than restarting at `(0s)`, `end` while suspended redraws nothing, a regionless suspend is silent, `begin` while suspended supersedes the interrupted wait, and a failing `stop` during `suspend` never breaks the write.
- **Migration:** `ConsoleInteractorAdapter.display_message` now brackets its write — `suspend`, print, `resume` in a `finally` — so every durable message, not only the retry notice, claims a clean line. The bracket adds no own exception guard because both indicator operations are contractually never-raise: `suspend`'s only failure path logs and continues, and `resume` merely reopens a region. Outside an open wait the pair is a genuine no-op, so a message written without a wait stays byte-identical; that no-region branch is pinned by the indicator's own `test_suspend_with_no_open_region_is_a_noop`. The `RecordingIndicator` double gained `suspends`/`resumes` counters, and a `RecordingConsole` snapshots both counters at the moment `print` runs, so the test pins the *interleaving* — the region already erased, not yet redrawn — rather than the mere totals; it fails `(0, 0) != (1, 0)` without the bracket and passes with it.
- **As-built:** `console_waiting_indicator.md` gained the `suspend`/`resume`/`_open_region`/`_release` operations and the `write_bracket` and `suspended_end` invariants; its `never_raise` and `hook_per_wait` entries were broadened to describe every operation and the suspend path. `console_interactor.md` gained the `durable_write_bracket` invariant and the bracketed `display_message` postcondition, with its dependency and delegation entries updated. The case file's fix state moved from "proven in the sandbox, not applied" to "applied".

## Verification
1. **Fused notice eliminated:**
   Run `teddy start` in an attached terminal against a configured model.
   Send a message whose completion returns empty content once so the retry loop emits its notice.
   Confirm the notice occupies its own line and the spinner resumes beneath it with the elapsed count continuing (e.g. `(6s)` then `(1m0s)`) rather than fused into one row.
2. **No wait, no change:**
   Run any command that prints a durable message outside a wait (e.g. a telemetry line before generation).
   Confirm the output matches a run without the bracket, because both operations are no-ops when no region is open.
