# Bug: Skipped Actions Narrate in Yellow on the Console
- **Status:** Resolved
- **Milestone:** None
- **Vertical Slice:** None
- **Specs:** None

## Symptoms
Expected: a skipped action's console narration renders in the terminal's default colour, identical to the narration of an action that actually ran. Both are the same canonical pair — the header line `{TYPE} - {description}` followed by the bare uppercase status — so nothing about a skip should read as a warning.

Actual: both skip lines are painted yellow. The text is identical in shape to a dispatched action's, only the colour differs, so a skip stands out from the run it belongs to.

Minimal reproduction: run any plan in which an action is skipped — deselect it in the plan reviewer, let a failure halt the remaining actions, or interrupt a run mid-plan — and compare the skip lines with the lines of the actions that ran.

## Context & Scope
### Regressing Delta
Commit `fcaa9830` ("fix(cli): narrate skipped actions like dispatched ones") rewrote `echo_skipped_action` in `src/teddy_executor/adapters/inbound/cli_formatter.py`. Before the commit the function emitted one fused yellow line, `[SKIPPED] {type}: {reason}`. The commit replaced that with the canonical two-line pair to satisfy the "Canonical Action Narration" law, and carried `fg=typer.colors.YELLOW` from the retired line onto both new lines.

The colour therefore predates the commit: `git show fcaa9830^:src/teddy_executor/adapters/inbound/cli_formatter.py` still shows the single yellow line. `fcaa9830` fixed the shape divergence and left the colour divergence in place.

Current emission site: `src/teddy_executor/adapters/inbound/cli_formatter.py:113-114`.

### Environmental Triggers
None. No session, configuration, or terminal capability is required to reach the narration: every skip funnels through `ActionExecutor._handle_skipped_action` (`src/teddy_executor/core/services/action_executor.py:79`), which calls `IUserInteractor.notify_skipped_action`, which delegates to the formatter.

### Ruled Out
- `ActionDispatcher.dispatch_and_execute`: the canonical narrator of a dispatched action writes the identical pair through bare `logger.info` at `action_dispatcher.py:134` and `:155`, with no styling argument anywhere. The dispatcher is not the source of the colour.
- The process root logging handler: `src/teddy_executor/__main__.py:48-53` configures `format="%(message)s"` over a plain `StreamHandler(sys.stderr)`, which renders records without ANSI escapes. Dispatched narration is therefore genuinely uncoloured, not merely uncoloured by accident of the terminal.
- Delivery channel as the cause: `Tee.__enter__` in `src/teddy_executor/core/utils/io.py` removes the root handlers and installs a `StreamHandler` over the tee'd `sys.stderr` with `%(message)s`, so logger records already reach `history.log`. The skip funnel's durability does not depend on `typer.secho`.
- The TUI reviewer: `src/teddy_executor/adapters/inbound/textual_plan_reviewer_execution.py:65` uses a skipped status only to map a synthetic `RunStatus` while formatting a detail pane. It assigns no colour, and `textual_plan_reviewer_helpers.py:213`'s `"M": "yellow"` is the M binding marker. The console is the only surface.
- The other yellow notices in the codebase — the `WARNING:` prefix in `console_interactor.py:246`, the retry notice in `planning_service.py:285`, and the replanning notice in `session_lifecycle_manager.py:756` — are warnings in their own right, not action-status narration. They are correct as they are.
- No other site renders an action status word: a search for `secho("SUCCESS"`, `secho("FAILURE"`, `secho("RUNNING"`, `secho("PENDING"`, and `secho("INTERRUPTED"` across `src/` returns nothing, so skips are the only styled status.

## Diagnostic Analysis
### Causal Model
Every skip is narrated by one funnel: `ActionExecutor._handle_skipped_action` calls `IUserInteractor.notify_skipped_action`, `ConsoleInteractorAdapter` delegates to `print_skipped_action`, and `console_interactor_helpers.print_skipped_action` delegates to `cli_formatter.echo_skipped_action`. That last function emits the canonical pair through two `typer.secho(..., fg=typer.colors.YELLOW, err=True)` calls.

A dispatched action of the same type and description is narrated by `ActionDispatcher.dispatch_and_execute`, which emits the same two strings through bare `logger.info`. The root handler renders those records as `%(message)s` to stderr with no styling.

So the two narrators produce the same text and differ only in the two `fg` arguments. The colour is a leftover from the retired fused one-liner, carried across `fcaa9830` when the shape was unified, and it is what makes a skip look different from the actions around it.

### Discrepancies
- [x] The skip funnel styles both narration lines yellow while the dispatcher renders the identical pair uncoloured, so one event has two visual shapes (Resolved: `echo_skipped_action` now narrates through `typer.echo`, so neither line carries an escape and the pair reads exactly like the dispatcher's).
- [x] The narration law might already forbid styling the pair (Resolved: it did not — the "Canonical Action Narration" law named only the shape, which is why `fcaa9830` unified the shape and carried the colour through; the law now states the styling half explicitly).
- [x] The fused one-line shape `[SKIPPED] {type}: {reason}` has already been retired (Resolved: `fcaa9830` replaced it with the canonical pair; the reason now lives in `ActionLog.details` and at debug level).
- [x] The colour might have been introduced by the shape-unification commit rather than retained by it (Resolved: the parent revision of `cli_formatter.py` already emitted a yellow line, so the commit retained the colour instead of adding it).
- [x] The dispatcher's narration might be styled too, making skips unexceptional (Resolved: it uses bare `logger.info`, and the root handler attaches no ANSI).
- [x] The styling divergence resisted measurement (Resolved: `click.echo` strips ANSI off a non-tty stream, so a `StringIO` capture reports no styling for either narrator; the probe now binds `sys.stderr` to a stream whose `isatty()` is `True`).
- [x] Dropping the `fg` arguments alone might be the whole fix (Resolved: it is not — `typer.secho` appends a `RESET_ALL` escape unconditionally because `typer.style` defaults `reset=True`, so the fix replaces `secho` with `typer.echo` and the narration carries no escape at all).
- [x] The component design docs might still describe the narration as colorized (Resolved: `console_interactor.md` claimed a "colorized skipped-action warning" and misnamed its module; its postcondition now states the canonical pair, its absence of styling, and `cli_formatter.echo_skipped_action` as the renderer, and the port doc's postcondition states the same absence of styling).

### Investigation History
1. Searched the production source for `yellow` and `SKIPPED`; observed exactly one action-status emission site, `cli_formatter.py:114`, plus warning-level notices unrelated to action status, which narrowed the search to that one function.
2. Read `cli_formatter.py`, `console_interactor.py`, and the console-interactor suite; observed the delegation chain `notify_skipped_action` to `print_skipped_action` to `echo_skipped_action`, and that `test_notify_skipped_action_narrates_header_then_status` pins `{"fg": typer.colors.YELLOW, "err": True}` on both lines, which showed the colour is currently asserted by the suite.
3. Read `action_dispatcher.py`; observed the canonical narrator writes `logger.info(f"{action_name}{log_desc}")` and `logger.info(status.value.upper())` with no styling, which established the divergence as colour-only.
4. Read `__main__.py`; observed `logging.basicConfig(level=INFO, format="%(message)s", handlers=[StreamHandler(sys.stderr)])`, which confirmed dispatched narration reaches the terminal uncoloured.
5. Inspected `fcaa9830` and its parent revision; observed the yellow one-liner replaced by the canonical pair with `fg=typer.colors.YELLOW` retained on both lines, which identified the colour as a carry-over rather than a new decision.
6. Read `core/utils/io.py` and `textual_plan_reviewer_execution.py`; observed that `Tee` re-points root handlers at the tee'd stderr with `%(message)s` and that the reviewer assigns no colour to a skipped log, which ruled out the delivery channel and the TUI as contributing surfaces and fixed the fix as dropping the two `fg` arguments.
7. Ran a first MRE driving both narrators with `sys.stderr` redirected into a `StringIO`; observed `'EXECUTE - The action that never ran\nSKIPPED\n'` with no `\x1b[` bytes, which showed that `click.echo` strips ANSI whenever the target stream is not a tty, so that capture could not measure styling at all. The same observation established that the yellow is TTY-visible only: a redirected log or CI transcript already renders the skip uncoloured.
8. Noticed that the same run's equality assertion was itself wrong; observed the dispatcher narrating `SUCCESS` where the skip narrates `SKIPPED`, which showed whole-block byte equality between the two narrators can never hold. The comparison was narrowed to the header line, which both narrators build identically, plus a per-line styling check on status lines whose words legitimately differ.
9. Ran the corrected MRE with `sys.stderr` bound to a terminal-claiming stream; observed `'\x1b[33mEXECUTE - The action that never ran\x1b[0m\n\x1b[33mSKIPPED\x1b[0m\n'` from the skip funnel against `'EXECUTE - The action that never ran\nSUCCESS\n'` from the dispatcher, and that the stripped header lines are byte-identical. This reproduced the symptom at runtime: `\x1b[33m` is the yellow SGR colour wrapped around both skip lines, while the dispatcher's lines carry no escape at all, so the two narrators differ in styling alone.
10. Ran the verification MRE against a replica with the two `fg=typer.colors.YELLOW` arguments dropped; observed `'EXECUTE - The action that never ran\x1b[0m\nSKIPPED\x1b[0m\n'`, which showed the yellow is gone but a trailing `RESET_ALL` escape survives. `typer.secho` routes through `typer.style`, whose `reset` parameter defaults to true, so it appends a reset even when no style is requested. The fix therefore removes the styling helper, not just its arguments: unstyled narration goes through `typer.echo`, matching the plain `logger.info` pair the dispatcher emits and the `typer.echo` the surrounding formatter already uses for every unstyled line.
11. Re-ran the verification MRE against the replica switched to `typer.echo`; observed `'EXECUTE - The action that never ran\nSKIPPED\n'` from the skip funnel against the dispatcher's `'EXECUTE - The action that never ran\nSUCCESS\n'`, with no escape on either side, byte-identical stripped headers, and the status words intact. This proved the fix in the sandbox without modifying production code and pinned `typer.echo` as the exact call.
12. Amended the "Canonical Action Narration" law to name the pair's styling alongside its shape, because the law's silence about colour is the reason the colour survived the commit that unified the shape. The law now forbids styling the pair, names `typer.echo` as the plain-narration call, and states plainly that this clause is stated rather than hook-enforced.
13. Audited `docs/` for any claim that a skipped action narrates in yellow, since the fix would now contradict it; observed one stale claim at `docs/architecture/adapters/outbound/console_interactor.md:64` — "Prints a colorized skipped-action warning through `cli_helpers.echo_skipped_action`" — which was wrong twice over, naming both a colour and a module (`echo_skipped_action` is defined in `cli_formatter.py` and reached through `console_interactor_helpers.print_skipped_action`). Every other yellow mention under `docs/architecture` is a warning-level notice that remains correct, and `docs/project/specs/` plus `PROJECT.md` carry no skip-styling claim at all.
14. Read `docs/architecture/core/ports/outbound/user_interactor.md` rather than assuming it repeated the colour claim; observed its `notify_skipped_action` postcondition described the two-line shape and the `ActionLog.details` reason but never mentioned styling, which showed its "a skip and a dispatch narrate identically" claim was only half true before this fix and is literally true after it. Corrected the console-interactor postcondition and completed the port postcondition with the styling half.

## Solution
### Root Cause
`echo_skipped_action` in `src/teddy_executor/adapters/inbound/cli_formatter.py` narrated a skipped action through `typer.secho(..., fg=typer.colors.YELLOW, err=True)` on both lines of the canonical pair, so a skip rendered yellow while the same pair rendered default-coloured when that action was dispatched through `ActionDispatcher`'s bare `logger.info`.

The colour is a carry-over with a second cause behind it. Commit `fcaa9830` replaced the retired fused one-liner `[SKIPPED] {type}: {reason}` with the canonical two-line shape and moved its `fg` argument onto both new lines: it fixed exactly what the "Canonical Action Narration" law specified, and the law said nothing about styling, so the colour passed straight through the commit meant to unify the narration. The law has been amended to state the styling half explicitly.

`typer.secho` is not "echo with an optional colour": it routes through `typer.style`, whose `reset` parameter defaults to true, so even an argument-less `secho` appends a `RESET_ALL` escape. The fix therefore removes the styling helper rather than its arguments, and narration now goes through `typer.echo`, which the surrounding formatter already uses for every unstyled line.

Verified in the sandbox replica and then applied directly to `src/`: the dispatcher's pair and the skip funnel's pair both carry no ANSI escape, differing only in their status word (`SKIPPED` versus `SUCCESS`).

No new structural check was registered. The defect has exactly one historical instance and this fix eliminates it; the existing `check-bracketed-status-prefix` hook still guards the narration shape; and the styling clause is stated in the law with its stated-not-enforced reach acknowledged. Registering a second hook would mean a new `.githooks/` module, a `.pre-commit-config.yaml` stage entry, and a `PROJECT.md` tooling row — three files past the small-change envelope of one production file plus its test — so the decision is recorded here for the reviewer to overrule rather than folded into a cosmetic fix. If a second coloured-status instance ever appears, that is the moment to generalise the check from the observed shape.

### Affected Components
- `src/teddy_executor/adapters/inbound/cli_formatter.py`: `echo_skipped_action` narrates through `typer.echo` with no styling. Fixed directly.
- `tests/suites/unit/adapters/outbound/test_console_interactor.py`: both skip-narration tests patch `typer.echo` and assert `{"err": True}`. That contract is stricter than "not yellow": any style keyword added later fails the assertion.
- `src/teddy_executor/adapters/outbound/console_interactor_helpers.py` and `ConsoleInteractorAdapter.notify_skipped_action`: unchanged pass-through delegates, so their behaviour is identical.
- `ActionExecutor._handle_skipped_action` and the `IUserInteractor.notify_skipped_action` port: unchanged. No signature, contract, or payload moved, so `tests/suites/unit/core/services/test_execution_orchestrator.py` and `tests/suites/unit/core/ports/outbound/test_user_interactor_contract.py` need no migration.
- `docs/architecture/ARCHITECTURE.md`: the "Canonical Action Narration" law now states the styling requirement, with the existing `check-bracketed-status-prefix` hook still guarding the shape and the styling clause recorded as stated rather than hook-enforced.
- `docs/architecture/adapters/outbound/console_interactor.md`: the `notify_skipped_action` postcondition now states the canonical pair, that neither line is styled, and the real renderer (`cli_formatter.echo_skipped_action`), replacing a claim that the narration was colorized and lived in `cli_helpers`.
- `docs/architecture/core/ports/outbound/user_interactor.md`: the port postcondition now states that neither narration line carries a style argument, so its "a skip and a dispatch narrate identically" claim covers styling and not only shape.
- No orphaned code: the `reason` parameter stays in use for the debug-level trace and for `ActionLog.details`.
