# Slice: Waiting-Indicator Teardown, Drawing Surface, and Banner Contraction
- **Status:** In Progress
- **Milestone:** None (ad-hoc)
- **Depends On:** None
- **Specs:** None
- **Prototype:** [`replica_console_waiting_indicator.py`](../../../spikes/debug/waiting-indicator/replica_console_waiting_indicator.py), [`replica_planning_generation_seam.py`](../../../spikes/debug/waiting-indicator/replica_planning_generation_seam.py)
- **Component Docs:** [WaitingIndicator](../../architecture/adapters/outbound/console_waiting_indicator.md), [Tee](../../architecture/core/utils/io.md), [PlanningService](../../architecture/core/services/planning_service.md)
- **Scope Slug:** `waiting-teardown`

## Goal
A user waiting on a slow model sees the persona named twice within three lines, an interrupt notice glued onto the spinner's own line, and the spinner's redraw byte stream inside `history.log`. Remove all three at their sources — the banner's duplicate copy, the erase moving to the interrupt-receiving thread, and the transient line drawing on the terminal behind the log mirror — while adding the elapsed wait time the transient line was missing.

## Context
- `docs/project/debugging/05-waiting-indicator-teardown-and-logs.md`: the case file for this defect, with all three causes and both behavioural fixes proven in sandbox replicas. Its `## Solution` is the specification this slice implements; nothing in `src/` has been touched yet.
- `core/utils/io.py`: `Tee.__enter__` replaces `sys.stdout` and `sys.stderr` with `_TeeWriter` for the whole turn, and `_TeeWriter` keeps the replaced stream as `_original`. `presentation_stream(stream)` unwraps it and returns any other stream unchanged.
- `adapters/outbound/console_waiting_indicator.py`: `WaitingIndicator(console, live_factory, exit_hooks)` gates on the **injected** console's `is_terminal`, builds its region through the injected factory, renders `{glyph} {message}` from a frame counter, and erases through `_teardown` after clearing `_live` and unregistering the hook.
- `adapters/outbound/console_interactor.py:54`: the console is built as `Console(theme=inline_code_theme(), stderr=True)` with **no explicit `file`**, so rich resolves `sys.stderr` at write time — after `Tee` has wrapped it.
- `core/services/planning_service.py`: `waiting_label(agent_name)` is the one wording source; the turn banner renders it at line 62 and the transient line at line 229, inside `_perform_generation_with_retry`, which `run_interruptible` executes on the `interruptible-call` daemon worker. `raise_interrupt` delivers SIGINT to the **main** thread.
- `core/utils/interrupt_guard.py`: the precedent for an injected clock — `monotonic: Callable[[], float]` supplied by the production bind site (`time.monotonic`) and by a controllable fake in tests.
- `tests/suites/unit/core/utils/test_io.py`: the existing `Tee` suite, the natural home for the new pure helper's cases.
- Measured non-terminal behaviour: with no terminal attached, rich's `Live` renders (six renders in a 0.5 s draw) but writes **zero bytes**, so a piped run and the in-process `CliRunner` harness can never observe the transient line. The acceptance journey therefore stays pinned by the existing suite, and the only acceptance change is migrating the assertion the banner contraction invalidates. That assertion is `test_ai_telemetry.py:217` (`Waiting for pathfinder to respond in combined_output`); the migration target is `Agent: Pathfinder` in the same `combined_output`, because `_echo_config_success` prints the canonical persona once at startup and both entry points call it unconditionally.
- Precedent for scope placement: `00-53`…`00-56` are ad-hoc slices under `Milestone: None (ad-hoc)`, because Milestone 04 is `Completed` and Milestones 05–08 enumerate requirements that do not include this defect.

## Scenarios

> As a user waiting on a slow or local model, I want to see how long the wait has been going so that a long generation is distinguishable from a hung process.

```gherkin
Given a terminal session and a model that takes over a minute to answer
When the plan is being generated
Then the transient line shows a parenthesised elapsed prefix that keeps growing
And the persona is named once, on that line, not twice
```

> As a user reading a session's audit trail, I want the animation kept out of it.

```gherkin
Given a run whose streams are mirrored into history.log by Tee
When the plan is being generated
Then history.log holds the turn header, the telemetry, and the retry notices
And it holds no spinner frame and no carriage return
```

> As a user who interrupts a long generation, I want the notice on a clean line.

```gherkin
Given a generation in flight on the interruptible worker
When I press q or Ctrl+C
Then the transient line is erased before the interrupt notice prints
And the cursor is visible at the shell prompt
```

## Edge Cases
- **Mirrored stream**: If the console's `file` is a `_TeeWriter`, then the region draws on the terminal behind the mirror, because the animation is terminal-only presentation while the banner and telemetry keep reaching the log.
- **Unmirrored stream**: If the console's `file` is any other stream, then the drawing console is the injected console itself, because a run without a `Tee` must stay byte-identical.
- **Non-terminal console**: If the injected console is not a terminal, then nothing is drawn and no hook is registered, because `Live.stop()` renders and would corrupt redirected logs — and the gate keeps reading the **injected** console, never the derived one.
- **Zero elapsed**: If the first frame renders, then the field reads `(0s)`, because the anchor is set at `begin` and floored to whole seconds.
- **Sub-minute**: If 45 seconds have elapsed, then the field reads `(45s)`.
- **Exact minute**: If 60 seconds have elapsed, then the field reads `(1m0s)`, because every unit from the highest nonzero is rendered and nothing is zero-padded.
- **Exact hour**: If 3600 seconds have elapsed, then the field reads `(1h0m0s)`, so `59m59s` to `1h0m0s` does not narrow the field.
- **Mixed**: If 3809 seconds have elapsed, then the field reads `(1h3m29s)`.
- **Retry inside one wait**: If a retry follows an empty response, then the anchor is not reset, because one region spans every attempt and the elapsed time is the user's actual wait.
- **Concurrent teardown**: If `end()` runs on the interrupting thread while the worker's late `finally` also calls it, then the region stops exactly once, because the check-then-clear of `_live` is guarded by one lock.
- **Normal completion**: If the completion succeeds, then `begin_waiting` and `end_waiting` each run once, on the worker thread.
- **Interrupted wait**: If the wait is interrupted, then `end_waiting` runs once more on the thread that catches `KeyboardInterrupt`, and the interrupt re-raises unchanged, because the worker's `finally` is unreachable from a real quit.
- **Abandoned region at exit**: If the process exits with the region open, then the exit hook still erases it, because that path is unchanged by the lock.

## Key Unknowns
- None. The case file's three causes are each proved by probe (entries 5, 6, 7) and both behavioural fixes are verified in `replica_console_waiting_indicator.py` and `replica_planning_generation_seam.py` with their original symptoms pinned by `01-interrupt-teardown-mre.py` and `02-tee-sink-mre.py`. The elapsed field's exact presentation was settled with the user (case file entry 19), and the non-terminal measurement (entry 12) closes the question of whether an acceptance test can observe the transient line.

## Impact
1. `[NEW]` `core/utils/io.presentation_stream` — One pure helper beside `Tee` unwrapping a `_TeeWriter` to its `_original`, so no caller imports the private class. Additive: no existing caller changes.
2. `[MIGRATE]` `WaitingIndicator.begin` — Derive the drawing console from `presentation_stream(self._console.file)`, returning the injected console untouched when nothing mirrors it. The terminal gate keeps reading `self._console`.
3. `[EXTEND]` `WaitingIndicator.__init__` — A fourth required constructor dependency, `monotonic: Callable[[], float]`, mirroring `InterruptGuard`. **Recorded migration plan for a shared seam (`git grep` count 3):** the parameter is added and every site migrated in the same commit — `create_indicator` binds `time.monotonic`, and the two unit construction sites pass a controllable fake. No default is provided, so constructor-injection purity holds and a missed site fails at import rather than silently inventing a clock.
4. `[NEW]` `console_waiting_indicator.format_elapsed` — The one pure formatter for the elapsed field: floor to whole seconds, `Ns` below a minute, `NmNs` below an hour, `NhNmNs` above it, no space, no padding, no day unit.
5. `[MIGRATE]` `WaitingIndicator._render` — Render `{glyph} ({elapsed}) {message}`, anchored at `begin` and never reset by a retry.
6. `[MIGRATE]` `WaitingIndicator` `_live` transitions — Guard the check-then-clear with one lock so `end()` on the interrupting thread cannot race the worker's late `finally` into a double stop.
7. `[MIGRATE]` `PlanningService.generate_plan` banner — Drop the `| {waiting_label(agent_name)}` term, leaving the turn and session only, because `_echo_config_success` states `Agent: <persona>` once at startup in every mode. `waiting_label` itself survives for the transient line.
8. `[MIGRATE]` `PlanningService.generate_plan` — Catch `KeyboardInterrupt` around the single `run_interruptible` call, erase the wait there, and re-raise unchanged, because the interrupt is delivered to the polling thread while the wait is held on the worker.
9. `[MIGRATE]` Acceptance and unit assertions that pin the removed banner wording — `tests/suites/acceptance/test_ai_telemetry.py` re-points to the startup identity line, and the two casing-suite docstrings lose their claim about a header that no longer names the persona.
10. `[MIGRATE]` Component docs and `ARCHITECTURE.md` — Record the derived drawing surface, the elapsed clock and its format rule, the teardown lock, the banner contraction, and the interrupt-thread erase; plus the deliberate divergence from slice `04-02`'s single-sourced-label invariant.

**Excluded from this slice:** `core/ports/outbound/user_interactor.py` and `adapters/outbound/console_interactor.py` are unchanged. The `draws_waiting_indicator()` predicate the case file designed was for a non-terminal non-pipeline run that kept the banner's wording; with the wording gone in every mode that case does not exist, so no port operation, adapter override, or composition-root wiring is needed.

## Deliverables
- [x] **Core** — Add `presentation_stream(stream)` beside `Tee` in `core/utils/io.py`, with unit cases for a mirrored stream unwrapping to its terminal and a plain stream passing through.
- [x] **Core** — Contract the turn banner to the turn and session only in `PlanningService.generate_plan`, migrating `test_ai_telemetry.py`'s banner assertion to the startup identity line and the two casing-suite docstrings, and add one unit case pinning that the turn header carries no waiting label.
- [x] **Core** — Erase the wait on the thread that catches `KeyboardInterrupt` around the single `run_interruptible` call in `generate_plan`, re-raising unchanged, with one case asserting the final erase happens on the calling thread after an interrupted wait and one control case asserting a completed wait erases exactly once.
- [x] **Adapter** — Draw the indicator's region on `presentation_stream(self._console.file)` while the terminal gate keeps reading the injected console, with unit cases proving a mirrored console draws on the terminal behind the mirror and an unmirrored console is used unchanged.
- [x] **Adapter** — Take `monotonic` as the fourth constructor dependency and render the parenthesised elapsed prefix through `format_elapsed`, migrating `create_indicator`, both unit construction sites, and the transient-line assertion in the same commit; cover `(0s)`, `(45s)`, `(1m0s)`, `(1h0m0s)`, `(1h3m29s)`, and one case proving a retry does not reset the anchor.
- [x] **Refactor** — Claim the open region under one per-instance lock (`_claim_live`) so a concurrent `end()` on the interrupting thread and the worker's late `finally` cannot hand the same region to both. Reclassified from Adapter after `spikes/debug/waiting-indicator/06-teardown-race-reachability.py` measured zero pre-lock double stops in 1000 rounds at a 1e-9 switch interval: the read-then-clear window is not reachable by scheduling, so no hermetic test can be its Red and the existing suite is the whole verification.
- [x] **Cleanup** — Update the `WaitingIndicator`, `Tee`, and `PlanningService` component pages and `ARCHITECTURE.md`, then sweep for stale references to the removed banner wording.

## Implementation Notes

### Deliverable 1 — `presentation_stream` (`core/utils/io.py`)
- The helper is one `isinstance(stream, _TeeWriter)` branch returning `stream._original`, and every other stream unchanged. The unmirrored branch is the *Unmirrored stream* edge case rather than defensive padding: a run without a `Tee` must keep drawing on the very object the interactor owns, so its output stays byte-identical.
- The two cases live in `tests/suites/unit/core/utils/test_io.py` as `TestPresentationStream`. They arrange the mirror through a real `Tee` over the existing `tee_log_path` fixture, so the assertion covers the composition the production turn actually creates, and the private `_TeeWriter` stays unimported — which is the whole reason the helper exists.
- Evidence: Red observed as `ImportError: cannot import name 'presentation_stream'` at collection; Green brought `test_io.py` to 11 passed; the Integration gate ran `make test` unfiltered to 2931 passed, 5 skipped. No application code outside `presentation_stream` changed, so no regression was classified.
- Refactor found nothing in scope: no duplicated logic, no hardcoded default, no silenced exception, and no shadow literal in the new tests.

### Deliverable 2 — Contracted turn banner (`core/services/planning_service.py`)
- The banner now renders `[{turn}] {natural session name}` and nothing else. `waiting_label` stays single-sourced in core because the transient line still renders it: this is a contraction of one surface, not a deletion of the wording. The helper's docstring was corrected in the same edit, since its stated invariant ("the banner and the transient indicator say the same thing from one source") is exactly what the contract ends.
- The new case lives in `tests/suites/unit/core/services/test_planning_service_waiting.py` because that file already resolves the whole `PlanningService` graph through `_service()`; the case reuses that arrange and adds only the ports `generate_plan` needs (prompt manager, context use case, interactor). It asserts the header's markup closes right after the session name (`"[02] demo[/cyan]"`), which is false while the label term is present and true exactly once it is gone.
- Evidence: Red observed as the failing assertion quoting the production banner itself (`'\n[cyan][02] demo | Waiting for pathfinder to respond...[/cyan]'`); Green brought the waiting suite to 5 passed; the first Integration run then failed on the migrated acceptance assertion alone, classified as a **Local Flaw** because the fix was confined to a test file already in this deliverable's scope. `slugify("Session with cost")` yields `session-cost`, not the `session-with-cost` I had hand-typed, so the assertion now derives the natural name from the same `session_name` the resume path was given. Final gate: `make test` 2932 passed, 5 skipped.
- The two casing suites (`test_echo_config_success_agent_casing.py`, `test_session_service_agent_casing.py`) were corrected at their docstrings rather than deleted: their assertions pin canonicalisation, which is still live because the persisted `agent_name` feeds the startup identity line and the transient label. Only their premise — that the turn header restates the persona — had become false.
- The acceptance re-point deliberately does **not** assert `Agent: Pathfinder`: that test resumes a hand-built session whose `01/meta.yaml` carries no `agent_name`, and `resume` passes `agent or meta.get("agent_name")`, so `_echo_config_success` renders no `Agent:` line on that path at all.
- Deferred to this slice's Cleanup deliverable: `tests/suites/integration/core/services/test_session_orchestration_integration.py:596` still quotes the old banner in a comment. It stays out of a banner-scoped commit.

### Deliverable 3 — Interrupt-thread erase (`core/services/planning_service.py`)
- The erase moved onto the thread that catches the quit: `try` around the single `run_interruptible(...)` call, `except KeyboardInterrupt` erasing and then re-raising unchanged. The call and its `except` live in an extracted seam, `_run_interruptible_generation`, rather than inline in `generate_plan`: the inline form pushed that method to 44 statements against ruff's `max-statements = 40` (`PLR0915`), and `generate_plan` was already three statements from the ceiling, so a `# noqa` would have papered over an overloaded method instead of fixing it. The worker-side `finally` inside `_perform_generation_with_retry` is deliberately untouched, because it still owns the clean-completion and completion-error paths; on the interrupt path it is unreachable, which is the defect itself.
- The assertion discriminates on **thread identity, not a call count**. Making the completion raise `KeyboardInterrupt` also runs the worker's `finally`, so the count is 1 before the fix and 2 after, and a count alone cannot witness the change. Red quoted the discriminator directly: `assert <Thread(interruptible-call, stopped daemon …)> is <_MainThread(MainThread, started …)>`.
- The erase is guarded by `if self._user_interactor:`, mirroring the `begin_waiting` guard in the retry loop. Unguarded, `end_waiting()` on a service built without an interactor would raise `AttributeError` **inside** the `except` and mask the user's quit — turning a cosmetic defect into a broken interrupt.
- The re-raise stays bare so the two boundary handlers (`__main__.py:679`, `session_cli_handlers.py:649`) keep owning the interrupt notice; `git grep "except KeyboardInterrupt" -- src` confirms nothing else in the planning layer intercepts it.
- Harness extraction: the whole-turn arrange introduced with deliverable 2's banner case became `_arrange_full_turn` plus `_drive_turn`, and all three whole-turn cases (header, interrupted wait, completed wait) share it instead of each copying fifteen lines.
- Evidence: Red observed as `1 failed, 6 passed` with the failure naming the worker thread as the last eraser; Green brought the waiting suite to 7 passed; the Integration gate ran `make test` unfiltered to 2934 passed, 5 skipped.
- Deferred to the teardown-lock deliverable: the check-then-clear of `_live` is still non-atomic across threads. It is correct today only because `_teardown` clears the reference before calling `stop()`, so the interrupting thread's erase and the worker's late `finally` cannot both stop the region. The lock belongs to the `WaitingIndicator` deliverable, not to this one.
- The commit was rejected once by the staged-file lint gate (`PLR0915 Too many statements (44 > 40)`), which is how the overload surfaced: tests never catch it, only the gate does. `make/git.mk` runs `pre-commit run` and continues, so the block came from the `git commit` hook and the tree stayed staged rather than reverted — the repair was an edit, not a redo. After the extraction, `uv run ruff check src/teddy_executor/core/services/planning_service.py` reports `All checks passed!`, the waiting suite holds at 7 passed, and `make test` runs 2934 passed / 5 skipped.

### Deliverable 4 — Drawing surface (`adapters/outbound/console_waiting_indicator.py`)
- The defect was one argument: `begin()` handed `self._console` to the injected factory, so the region drew through a console whose `file` resolves at **write** time — and `Tee` has already replaced `sys.stderr` by then.
- The asymmetry that dictates the fix's shape: rich resolves `Console.is_terminal` at **construction** but `Console.file` at **write time**. The gate therefore keeps reading the injected console — early-resolved, correct, and it answers "is anyone watching" — while only the drawing surface derives a second console from `presentation_stream(self._console.file)`.
- `presentation_console(console)` returns the injected console itself when no mirror stands between it and the terminal, so the unmirrored path is byte-identical by construction rather than merely equivalent: `terminal is stream` short-circuits before any sizing is read. The existing `test_the_region_opens_on_the_injected_console` (`assert live.console is console`) therefore still holds and was deliberately not weakened into a `is not None` check.
- The derived console is built as `Console(file=terminal, width=console.width, height=console.height)`. The explicit sizing is required, not cosmetic: `presentation_console` reads both, and a console without them probes `os.get_terminal_size(self.file.fileno())`, a `fileno` landmine under captured streams. It also drops `inline_code_theme()`, which the case file ruled out as a constraint (entry 8): the transient line renders a `Text` with the named `cyan` style, and rich exposes no public theme accessor to copy anyway.
- Arrange: the mirrored case drives a **real** `Tee` over an `io.StringIO`, because `presentation_stream` discriminates on `isinstance(stream, _TeeWriter)` — a hand-rolled fake cannot drive the unwrap, and importing the private writer would defeat the helper's whole purpose. The console is built the way the adapter builds it (`stderr=True`, no explicit `file`, so its file resolves late) plus `force_terminal=True` because the gate must pass under pytest's captured streams, and explicit `width`/`height` for the reason above.
- Evidence: Red observed as `1 failed, 10 passed`, failing on `assert drawn.console is not console`, which proves the case discriminates on the drawing surface rather than on anything incidental; Green brought the indicator and io suites to 22 passed; the Integration gate ran `make test` unfiltered to 2935 passed, 5 skipped — the previous 2934 plus this case.
- Deferred to this slice's Cleanup deliverable: the `WaitingIndicator` component page and `ARCHITECTURE.md` still describe the region as drawing on the injected console, and `presentation_console` has no documented entry yet.

### Deliverable 5 — Elapsed clock and prefix (`adapters/outbound/console_waiting_indicator.py`)
- `monotonic` became a **required** fourth constructor dependency, mirroring `InterruptGuard`. The audit held: only three sites construct the class — the module's own `create_indicator` plus `_indicator` and `_failing_indicator` in the unit suite — and `create_indicator` binds `time.monotonic` internally, so both of its callers (`console_interactor.py:60` and the live integration suite) needed no edit at all. The whole migration is therefore one commit over three files.
- The anchor is taken beside `self._frame = 0` on the **open path only**, because `begin()` returns early when a region is live. A retry calls `begin_waiting` again with the next label, so it replaces the label and returns before the anchor line — which is precisely why the field measures the user's whole wait rather than restarting at the retry notice. Proven by `test_a_retry_does_not_reset_the_elapsed_anchor` (`(1m30s)` after 90 s across a relabel), not merely asserted.
- `format_elapsed(seconds)` is one pure helper beside the frame constants: it floors with `int()`, renders `Ns` below a minute, `NmNs` below an hour, and `NhNmNs` above it, with no space, no zero-padding, every unit from the highest nonzero, and no day unit. `SECONDS_PER_MINUTE` and `SECONDS_PER_HOUR` are module-level code constants, consistent with the existing presentation-frames exception to Centralized Configuration rather than settings.
- The transient line is now `{glyph} ({elapsed}) {message}` styled cyan, so the persona the case file kept reaches the reader behind a parenthesised elapsed prefix.
- Arrange: the suite defines its own `ControllableClock`, exactly as `test_interrupt_guard.py` does — no shared clock fake exists in the harness and none was invented. It opens at **1000.0**, not `0.0`, so a defect that rendered the absolute clock instead of the delta would read `(16m40s)` and fail loudly instead of coincidentally passing as `(0s)`. `_indicator` takes the clock as an optional argument, so the eight pre-existing cases keep their three-value unpack.
- The one assertion pinning the line's bytes was migrated in this commit: `first.partition(" ")` splits on the first space, so the message half became `(0s) Waiting for pathfinder to respond...`. `endswith(NEXT_LABEL)`, `render() == SPINNER_FRAMES[0]`, and the live suite's `LABEL in drawn` all survive the prefix and were left alone.
- Evidence: Red observed as `ImportError: cannot import name 'format_elapsed'` at collection — `format_elapsed` existed nowhere in `src/`; Green brought the indicator and io suites to 32 passed; the Integration gate ran `make test` unfiltered to 2945 passed, 5 skipped.
- Count correction against the plan's own forecast: the forecast said 25 and 2938 by counting the formatter permutation as one test. Pytest counts each `parametrize` row, so seven rows landed instead of one and the totals are 32 and 2945 (2935 + 10). Both are internally consistent: the indicator suite holds 21 and `test_io.py` holds 11.
- Deferred to this slice's Cleanup deliverable: the `WaitingIndicator` component page and `ARCHITECTURE.md` must record the derived drawing surface, `presentation_console`, the required `monotonic` dependency, `format_elapsed`'s format contract, and the two constants under the presentation-frames exception.

### Deliverable 6 — Atomic teardown claim (`adapters/outbound/console_waiting_indicator.py`), reclassified Adapter → Refactor
- **This deliverable has no Red, and none can exist.** The proposed concurrency case passed against unpatched production code (turn 43: `22 passed` where the plan predicted `1 failed, 21 passed`), so shipping it would have been a false claim of verification. The reason is structural: production clears `_live` *before* anything that can block, so a blocking `stop()`, a blocking `unregister`, or a fired exit hook all leave the second caller seeing `None`. The only genuine window is the handful of bytecodes between reading `_live` and storing `None`, and no permitted test technique can force a preemption there.
- **Probe evidence:** [`06-teardown-race-reachability.py`](../../../spikes/debug/waiting-indicator/06-teardown-race-reachability.py) replays the pre-lock check-then-clear against the atomic claim, mirroring the production attribute access exactly, and counted `unlocked double stops: 0` and `locked double stops: 0` over 1000 rounds per variant at `sys.setswitchinterval(1e-9)`, restoring 0.005 on exit. The window is therefore unreachable by scheduling, not merely rare.
- `_claim_live()` transfers ownership inside one **per-instance** `threading.Lock` and returns `None` when no region is open, so `end()`'s fast path and `_teardown`'s early return keep their no-op semantics and `test_an_unbalanced_end_is_a_silent_noop` is untouched. The lock is per instance rather than module-level like the three existing precedents (`suppressed_logging.py`, `web_content_cache_adapter.py`, `stdin_ownership.py`), because the guarded state is per indicator and a module global would serialise unrelated waits.
- The lock is **not** held across `live.stop()`. `atexit` runs its hooks while daemon threads may still be alive, so a worker frozen inside a terminal write while holding that lock would hang the interpreter at shutdown.
- The hazard is real and this slice created it: before deliverable 3 only the worker called `end_waiting`, so the two-thread window did not exist. The atomic claim is cheap and preserves the `hook_per_wait` invariant better than a check-then-clear that merely happens to be safe at today's switch interval.
- Turn 43's three test edits were reverted in full, not trimmed: the threading/context-manager imports, the list-backed `stops` counter with its `stop_count` property (which existed only to make the deleted case's double stop countable), and the race case with its two helpers. The test module is byte-identical to `497e68ef`, so the slice mutates no test for this deliverable.
- Evidence: `make test` unfiltered ran 2945 passed / 5 skipped — the same count as deliverable 5, which is precisely what a Refactor that adds no test must produce — with the indicator suite still at 21 cases and `test_io.py` at 11.
- Deferred to this slice's Cleanup deliverable: the `WaitingIndicator` component page and `ARCHITECTURE.md` must also record the lock, the per-instance scope, and the reason teardown is claimed rather than check-then-cleared.

### Deliverable 7 — As-Built update and stale-reference sweep (four documentation pages, one test comment, one case-file correction)
- **As-Built needed no edit, and that is the finding.** All three component pages already carried `Status: Implemented` — they were written as implemented components — and all three were already linked from `ARCHITECTURE.md`'s Component Map. The slice's `Impact` names those three plus `core/utils/io.presentation_stream`, and excludes `user_interactor.py`; the exclusion is covered by not touching it. No status change and no map entry were manufactured to look busy.
- **Three entries were corrected rather than extended, because each had become false.** `planning_service.md` gave `_perform_generation_with_retry`'s `KeyboardInterrupt` as "the region closes before the interrupt propagates", which asserts the worker's `finally` runs on a quit — it does not, and that unreachability *is* the defect. The `frame_counter` invariant claimed successive refreshes read no clock, which stopped being wholly true once the elapsed field did. And `create_indicator`'s postcondition knew nothing of the clock it now binds. `interrupt_erase`, `elapsed_field`, `teardown_claim`, `presentation_console`, `format_elapsed`, `_claim_live`, and the two unit-boundary constants were added beside the corrected entries.
- **The seam's signature was read from source, never inferred.** `_run_interruptible_generation(messages, model, meta, llm_overrides, *, agent_name) -> tuple[Any, int, str, float]` came from the module verbatim, because the page's convention documents private helpers with full signatures and a misstated one would be worse than an omitted section.
- **The pre-edit grep matched five files where the plan predicted two, and the miss is recorded rather than smoothed over.** `console_interactor.md` and `user_interactor.md` quote `begin_waiting`/`end_waiting` as live port operations and reference neither the removed wording nor a frame-only counter, so they needed no edit; `ARCHITECTURE.md` was already in scope; the remaining two are the pages being edited. Wrong on the letter, right on the substance.
- **The sweep also found a stale claim the wording grep could never see.** `docs/project/debugging/05-waiting-indicator-teardown-and-logs.md` stated in bold that "nothing in `src/` has been touched", which was true at triage and is false now. A resolved bug record that understates its own resolution misleads the next reader into redoing the work, so the lead-in now records delivery by this slice and the closing triage sentence is in past tense. It is a delivery-state claim, not a wording quote — which is exactly why grepping for `Waiting for` could not surface it.
- `test_session_orchestration_integration.py:596` lost its `| Waiting for ...` parenthetical: the assertion beneath it checks only `"[01]"`, so the comment described bytes no surface emits.
- `format_elapsed`'s documented contract (floor to whole seconds, no padding, every unit from the highest nonzero) matches the shipped helper, and `SECONDS_PER_MINUTE`/`SECONDS_PER_HOUR` are registered under the existing presentation-frames exception to Centralized Configuration rather than as new settings — a calendar-arithmetic boundary, not a tunable.
- Evidence: `make test` unfiltered ran 2945 passed / 5 skipped — unchanged, as a docs-only deliverable must be. The sweep's classification stands: every surviving `Waiting for` in `src/` and `tests/` is a live transient label (`waiting_label` itself, seven test constants across five files, two port-contract calls), and every occurrence under `docs/` is a delivered historical record (`debugging/05-*`, `slices/04-02`, this slice's own notes).

## Verification
1. **Elapsed prefix:**
   Run `uv run teddy start -m "plan a small refactor"` against a slow or local model.
   Confirm the transient line reads `⠼ (3s) Waiting for <persona> to respond...` and that the field grows through `1m0s` without narrowing.
2. **Banner contraction:**
   Confirm the turn header reads `[01] <session>` with no waiting suffix, and that `Agent: <persona>` appeared once at startup.
3. **Clean audit log:**
   Run a generation to completion, then inspect `.teddy/sessions/<session>/history.log`.
   Confirm it holds the turn header, the telemetry, and any retry notice, and no spinner frame or carriage return.
4. **Interrupt teardown:**
   Start a long generation and press `q`, then `Ctrl+C` on a second run.
   Confirm the interrupt notice starts on its own line and the shell prompt is clean in both cases.
