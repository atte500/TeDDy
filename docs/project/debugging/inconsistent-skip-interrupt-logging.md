# Bug: Inconsistent Skip and Interrupt Console Logging
- **Status:** Resolved (narration fixed in this session; interrupt cluster handed off)
- **Milestone:** None (cross-cutting console/report semantics; no active milestone owns the skip and interrupt surfaces)
- **Vertical Slice:** None
- **Specs:** None

## Symptoms

The terminal narration of a plan disagrees with itself depending on *why* an action did not run, and the interrupt flow names itself differently in each mode. Expected versus actual, as observed:

1. **Deselected action.** Expected the canonical two-line shape (`EXECUTE - <description>`, then `SKIPPED`). Actual: one yellow line `[SKIPPED] EXECUTE: User deselected this action in the plan reviewer.`, with no header line carrying the action's description.
2. **Plan reviewer quit (`q`).** Expected the executed actions to narrate normally, the remaining ones to render `SKIPPED`, then a framed prompt. Actual: `[SKIPPED] EXECUTE: Execution aborted by user.` repeated per action, the manually executed actions silent, then the bare line `Plan aborted by user.` and an unframed `Plan aborted. How do you want to proceed?`.
3. **Empty reply on an interrupted plan.** Expected `report.md` to be persisted before the session ends, so a later `teddy resume` cannot replay a half-executed plan. Actual: no `report.md` is written at all.
4. **Vocabulary.** `ABORT`/`ABORTED` and `Interrupted by user (q). To continue the session, use \`teddy resume\`.` are inconsistent with the `q` interrupt path in yolo mode. Expected one vocabulary (`INTERRUPT`/`INTERRUPTED`) and the framed message `--- MESSAGE from TeDDy ---` / `Plan interrupted (pressed \`q\`). How do you want to proceed?` in *both* approval modes, with `Session terminated. To continue the session, use \`teddy resume\`.` on an empty reply.
5. **Yolo-mode skipped actions.** Expected the same two-line `SKIPPED` rendering for actions the interrupt drain never ran. Actual: one yellow `[SKIPPED] ... Interrupted by user.` line each.
6. **Manual `x` execution interrupted.** Expected the action to be logged `INTERRUPTED`, exactly as an in-flight yolo action is. Actual: the worker swallows the failure into `ExecutionStatus.FAILURE` with no console narration.
7. **Skip-on-failure cascade.** Expected the same two-line shape. Actual: the `[SKIPPED] EXECUTE: Skipped because a previous action failed. (Hint: use 'Allow Failure: true' ...)` line repeated verbatim per action.

Minimal reproduction: any two-action plan in the reviewer; deselect one and submit (symptom 1), or press `q` (symptoms 2, 3, 4); alternatively run `-y` and press `q`/Ctrl+C mid-batch (symptoms 4, 5). Symptom 6 needs `x` on a long-running EXECUTE followed by `q`/Ctrl+C.

## Context & Scope

### Regressing Delta

No single regressing commit: this is a *never-migrated* seam, not a regression.

- The canonical per-action narration was introduced with the dispatcher (`src/teddy_executor/core/services/action_dispatcher.py`, `dispatch_and_execute`), whose two `logger.info` calls define the `{TYPE} - {description}` + `{STATUS}` shape.
- The skip path kept its own renderer (`src/teddy_executor/adapters/inbound/cli_formatter.py`, `echo_skipped_action`), reached through `ConsoleInteractorAdapter.notify_skipped_action` → `console_interactor_helpers.print_skipped_action`. Every skip therefore bypasses the dispatcher shape by construction.
- `a6330177 feat(manual-execution-ordering)` added `_emit_preexecuted_console_prelude`/`_emit_preexecuted_console_log` to `src/teddy_executor/core/services/execution_orchestrator.py` so hand-executed actions narrate on submission — but the prelude is called only from `_process_plan_actions`, which the `reviewed_plan is None` branch never reaches.
- The abort vocabulary predates the interrupt work: `RunStatus.ABORTED` and `_handle_aborted_execution` were written when the reviewer quit was the only interrupt, and the later two-phase SIGINT drain (Bug 58) added `ActionStatus.INTERRUPTED` and `RunStatus.INTERRUPTED` without retiring them.

### Environmental Triggers

- A TTY session, because the reviewer only mounts when `require_approval` is true (`--no-yolo`, the default), and `q` in yolo mode comes from the quit-key listener self-delivering SIGINT.
- `logging` is configured once at import time in `src/teddy_executor/__main__.py` (`logging.basicConfig(level=INFO, format="%(message)s", handlers=[logging.StreamHandler(sys.stderr)], force=True)`), so both narration families write to stderr. The asymmetry is format, not stream.

### Ruled Out

- **Stream interleaving.** Both the dispatcher's `logger.info` lines and `echo_skipped_action`'s `typer.secho(..., err=True)` write to stderr, so the scrambled ordering in the report is not two streams racing.
- **The report formatter.** `report.md` and the terminal are independent render paths; changing console narration cannot alter the report's action logs.
- **`ActionStatus.INTERRUPTED` missing.** Both enums already carry `INTERRUPTED` (`execution_report.py`), and the dispatcher already maps `shell_output["interrupted"]` to it, so R9/R5 need no new enum member.
- **`ask_question` lacking the framed banner.** `ConsoleInteractorAdapter._display_ask_header` already renders `\n--- MESSAGE from {name} ---`, a blank line, the body, and a spacer, so the requested interrupt message needs no new renderer.

## Diagnostic Analysis

### Causal Model

**Narration.** `ActionDispatcher.dispatch_and_execute` is the single canonical narrator of a dispatched action: it logs `"{TYPE}{ - description}"` then the uppercase status, both to stderr, and stays silent for `MESSAGE`. Every other narration site re-implements that shape ad hoc:

- **Skip.** `ActionExecutor._handle_skipped_action` calls `IUserInteractor.notify_skipped_action(action, reason)`, which `ConsoleInteractorAdapter` forwards to `print_skipped_action` → `echo_skipped_action`, rendering one yellow `[SKIPPED] {TYPE}: {reason}` line. Because the reason is concatenated into the same line, the action's description and its status never render in the canonical shape. Every skip in the system funnels here: deselection, halt-after-failure, interrupt drain, and reviewer abort.
- **Manual replay.** A hand-executed action runs `dispatcher.dispatch_and_execute` under `_execute_silently`, which lowers the dispatcher logger to WARNING *and* redirects both streams, so the dispatch is silent by construction. `_emit_preexecuted_console_prelude` re-emits the two lines later, from inside `_process_plan_actions`.

**Reviewer quit.** `q` triggers `ReviewerApp.action_cancel`, which cleans pending temp files and calls `self.exit(None)`; `IPlanReviewer.review()` returns `None`, so `ExecutionOrchestrator.execute` takes `_handle_aborted_execution(plan, start_time, message)` instead of `_process_plan_actions`. That branch (a) reuses the logs of already-executed actions, (b) sends every remaining action through `_handle_skipped_action` with the literal reason `"Execution aborted by user."`, and (c) overwrites the run status with `RunStatus.ABORTED`. It never calls `_emit_preexecuted_console_prelude`, so manually executed actions produce no console lines at all, while each untouched action screams in yellow.

**Session boundary.** `SessionOrchestrator.execute` routes a session report through `_handle_aborted_session`, which fires only when `run_summary.status == RunStatus.ABORTED`: it prints the bare line `Plan aborted by user.`, calls `ask_question("Plan aborted. How do you want to proceed?")` (which renders the framed banner the user wants), and returns `None` when the reply is empty. `None` is overloaded to mean "terminate", so `execute` prints `Session terminated. To continue the session, use \`teddy resume\`.` and returns before `lifecycle_manager.finalize_turn(...)` — the only writer of `report.md`.

**Yolo interrupt.** The two-phase guard's EXECUTING bracket makes the first SIGINT set `interrupt_guard.interrupted`; the orchestrator's action loop then sends the remainder through `handle_skipped_action(action, INTERRUPT_REASON)` — yellow one-liners, and `ActionStatus.SKIPPED`, so `RunStatus.INTERRUPTED` is never derived from a drain. The in-flight action is the only one that can report `INTERRUPTED`, and only when the shell adapter flagged the kill. After the report is returned and finalized, `_orchestrate_session_loop` notices `interrupted` and prints `format_interrupt_notice(source)` (`Interrupted by user (q). To continue the session, use \`teddy resume\`.`) before breaking — a notice, not a prompt, so the two modes diverge in both vocabulary and interaction.

### Discrepancies

- [x] Deselected action rendered one yellow line instead of the canonical `{TYPE} - {description}` + `SKIPPED` pair. (Resolved: reproduced in MRE 01, proven in the sandbox replica via MRE 04, applied to `cli_formatter.echo_skipped_action`, verified by a green suite.)
- [x] Skip-on-failure rendered the same one-line shape, repeated verbatim per action. (Resolved: same funnel and same fix; MRE 04 showed `CREATE - The action halted by the failure` / `SKIPPED` while the reason stayed in `ActionLog.details`.)
- [x] Reviewer `q` rendered every untouched action as `[SKIPPED] ... Execution aborted by user.` and narrated nothing for manually executed actions. (Resolved: diagnosed — MRE 02 printed only that line, nothing for the hand-executed READ, and `ABORTED` as the run status; `_handle_aborted_execution` skips `_emit_preexecuted_console_prelude` and substitutes a fabricated reason literal. The one-line shape is fixed by the narration change; the missing prelude and the literal are handed off.)
- [x] Reviewer `q` printed `Plan aborted by user.` plus an unframed prompt. (Resolved: diagnosed — `_handle_aborted_session` prints the bare line itself, then prompts with `Plan aborted. How do you want to proceed?`, which `ask_question` frames. Handed off.)
- [x] An empty reply on the interrupted plan returned `None`, so `finalize_turn` never ran and `report.md` was never written. (Resolved: diagnosed — `None` conflates "terminate" with "no report", and `finalize_turn` both writes `report.md` and transitions the turn, so the fix is to split persistence from transition. Handed off.)
- [x] `ABORT`/`ABORTED` coexisted with the existing `INTERRUPT`/`INTERRUPTED`. (Resolved: diagnosed — `_handle_aborted_execution` forces `RunStatus.ABORTED` and `session_orchestrator.py:533` keys on it, so the rename is a producer/consumer pair; an ordered non-breaking migration is handed off.)
- [x] The yolo interrupt printed `format_interrupt_notice` instead of the framed prompt. (Resolved: diagnosed — the notice is emitted from exactly two boundaries, `session_cli_handlers.py:624,654` and `__main__.py:676,680`; both are handed off to one shared prompt flow.)
- [x] Yolo-drained actions reported `SKIPPED` in the one-line shape. (Resolved: reproduced in MRE 03 and fixed by the same narration change; a drained action now reads `EXECUTE - <description>` / `SKIPPED`, exactly like every other skip.)
- [x] A manual `x` execution interrupted with `q`/Ctrl+C was neither narrated nor recorded as `INTERRUPTED`. (Resolved: mechanism read-verified — `enter_executing()` is entered only inside `_process_plan_actions`, so while the reviewer hand-executes, the guard is in WAITING and its handler raises `KeyboardInterrupt`, which neither `_execute_silently`'s worker nor `orchestrate_execution`'s `except Exception` turns into an `ActionLog`. The exact TUI-visible outcome still needs a live `x`+`q` session, so the Developer confirms it while landing the fix.)

### Investigation History

1. Located every skip emitter via `git grep`; found the funnel is single-sited at `ActionExecutor._handle_skipped_action` → `cli_formatter:101`, which means a format change belongs there rather than at each call site.
2. Read `action_dispatcher.py` and confirmed the canonical narration is two `logger.info` lines (`{TYPE} - {desc}`, then `{STATUS}`), giving the exact target shape for skips.
3. Read `execution_orchestrator.py` and confirmed `_handle_aborted_execution` stamps `"Execution aborted by user."` on every unexecuted action, forces `RunStatus.ABORTED`, and never calls `_emit_preexecuted_console_prelude`.
4. Read `session_orchestrator.py` and confirmed `_handle_aborted_session` prints `Plan aborted by user.`, prompts via `ask_question`, and returns `None` on an empty reply, which short-circuits `finalize_turn`.
5. Read `interrupt_guard.py` and `execution_orchestrator.py`'s drain loop; confirmed the first EXECUTING SIGINT sets `interrupted` and that the drain routes the remainder through `handle_skipped_action(..., INTERRUPT_REASON)` with `ActionStatus.SKIPPED`.
6. Read `textual_plan_reviewer_app.py` and confirmed `q` is `action_cancel` → `self.exit(None)`, so `review()` returns `None` and the abort branch is taken with no prelude.
7. Read `console_interactor.py` and confirmed `ask_question` already renders `--- MESSAGE from {name} ---` framing, so the requested interrupt message needs no new renderer; `_execute_silently` proves manual actions are silent by construction.
8. Confirmed via `__main__.py` that `logging` targets stderr with `force=True`, ruling out stream interleaving as the cause of the format asymmetry.
9. Wrote and ran MRE 01 (real orchestrator, executor, dispatcher, assembler and skip renderer): stderr showed `[SKIPPED] CREATE: User deselected this action in the plan reviewer.` and `[SKIPPED] CREATE: Skipped because a previous action failed. (...)` around `EXECUTE - The one action that runs` / `FAILURE`, confirming two narration contracts for one event.
10. Wrote and ran MRE 02 (a reviewer double hand-executes one action, then returns `None` as `action_cancel` does): stderr showed only `[SKIPPED] CREATE: Execution aborted by user.`, nothing for the manual READ, and the run reported `ABORTED` despite a successful action — confirming the missing prelude and the forced status.
11. Wrote and ran MRE 03 (a guard double sets the drain flag mid-dispatch): stderr showed `EXECUTE - First action` / `SUCCESS` then `[SKIPPED] EXECUTE: Interrupted by user.`, with run status `SUCCESS`, proving the drain elects `SKIPPED` and that a batch interrupt never reaches `RunStatus.INTERRUPTED`.
12. Read `execution_report.md.j2` end to end: `render_action_summary` is invoked for every log and its `{% else %}` branch emits `- **Details:** \`<reason>\`` for a string detail, so the skip reason survives in `report.md` once it leaves the console.
13. Built `spikes/debug/inconsistent-skip-interrupt-logging/replica_cli_formatter.py` with the canonical renderer and ran MRE 04 through the real orchestrator/executor/assembler: stderr showed `CREATE - The deselected file` / `SKIPPED`, `EXECUTE - The one action that runs` / `FAILURE`, `CREATE - The action halted by the failure` / `SKIPPED`, with both reasons intact in `report.action_logs[...].details`.
14. Applied the replica renderer to `src/teddy_executor/adapters/inbound/cli_formatter.py`, replaced the single console assertion with two branch tests (with and without a description), and ran `make test`: 2920 passed, 5 skipped.

## Solution

### Root Cause

Two independent narration contracts exist for the same event. `ActionDispatcher` owns the canonical `{TYPE} - {description}` + `{STATUS}` pair for dispatched actions, while every non-dispatched outcome (deselected, halted, interrupt-drained, aborted) funnels through `ActionExecutor._handle_skipped_action` into a single yellow `[SKIPPED] {TYPE}: {reason}` line that embeds the reason where the description and status belong. Compounding it, the reviewer-quit branch fabricates its own reason, forces a parallel `RunStatus.ABORTED` that the session boundary keys on, and skips the prelude that replays hand-executed logs; and the empty-reply termination reuses `None` for two different facts ("no report" and "session over"), which is what silently drops `report.md`.

Verification status, partitioned. The narration defect was reproduced (MRE 01, MRE 03), proven in a sandbox replica (`replica_cli_formatter.py` driven by MRE 04), and then **resolved directly in production code** — one production file (`adapters/inbound/cli_formatter.py`) plus its one matching test — and verified by a green suite. Dropping the reason from the console loses nothing because `render_action_summary` renders it as `- **Details:**` in `report.md`.

The interrupt cluster could not be resolved directly: it spans the orchestrator, the session orchestrator, the reviewer execution seam, two CLI boundaries, the status enum, and the lifecycle manager's only report writer, well past the one-production-file bound. It is handed off with the ordered, non-breaking migration recorded at the end of the next section.

### Affected Components

The narration components (`cli_formatter.py` and the console adapter chain) are resolved in this session; the rest carry the Developer handoff prescribed at the end of this section.

- `action_executor.py`: the single skip funnel; owns whether a skip narrates in the canonical shape and which status it records.
- `cli_formatter.py`: **resolved in this session.** `echo_skipped_action` now narrates the canonical `{TYPE} - {description}` + `SKIPPED` pair, traces the reason at debug level, and the two unit tests in `test_console_interactor.py` pin both branches.
- `console_interactor_helpers.py` / `console_interactor.py`: behaviour unchanged, docstrings stale. `print_skipped_action` and `notify_skipped_action` still describe the emission as a "colorized warning"; correct both in the commit that touches the port, because they exceed this session's one-production-file bound.
- `execution_orchestrator.py`: `_handle_aborted_execution` (reason literal, forced `RunStatus.ABORTED`, missing prelude) and the drain loop's `SKIPPED` vs `INTERRUPTED` choice.
- `session_orchestrator.py`: `_handle_aborted_session` (bare `Plan aborted by user.` line, unframed prompt, `None` conflating termination with no-report).
- `session_lifecycle_manager.py`: `finalize_turn` is the only `report.md` writer; any interrupt path that must persist a report has to reach it.
- `session_notices.py` / `interrupt_guard.py`: `format_interrupt_notice`, `INTERRUPT_REASON`, `RESUME_HINT` — the deprecated notice strings.
- `session_cli_handlers.py` / `__main__.py`: the two boundaries that emit `format_interrupt_notice` and must instead drive the framed prompt.
- `textual_plan_reviewer_execution.py`: `orchestrate_execution`/`_execute_silently` — the manual `x` path whose interrupt must record `INTERRUPTED`.
- `execution_report.py`: `RunStatus.ABORTED` retirement in favour of the existing `INTERRUPTED`.
- `execution_report.md.j2`: renders `run_summary.status.value` verbatim, so the rename is report-visible.

Handoff order for the interrupt cluster. Each step leaves the suite green on its own.

1. **Docstrings, no behaviour change.** Correct `print_skipped_action` and `ConsoleInteractorAdapter.notify_skipped_action`, which still promise a "colorized warning".
2. **Prelude on the reviewer-quit path.** Call `_emit_preexecuted_console_prelude` from `_handle_aborted_execution` before skipping the remainder, so a hand-executed action narrates exactly as it does under `_process_plan_actions`.
3. **One reason literal.** Replace the fabricated `"Execution aborted by user."` with the shared `INTERRUPT_REASON`, so the reviewer quit and the SIGINT drain describe the same event in the same words.
4. **Run-status rename, widening first.** Teach the consumer to accept both (`session_orchestrator.py:533` matches `ABORTED` or `INTERRUPTED`), flip `_handle_aborted_execution` to force `INTERRUPTED`, then drop the `ABORTED` arm and finally the enum member. Three tests pin the old value and must move last: `test_execution_orchestrator.py:237`, `test_execution_orchestrator_execution_marker.py:150`, `test_q_cancel_message_terminal_output.py:182`.
5. **Keep the run status forced, not derived.** The assembler only derives `INTERRUPTED` from an `ActionStatus.INTERRUPTED` log, and on a reviewer quit nothing was in flight, so the run status must remain an explicit producer decision — the session boundary needs a run-level signal to prompt at all. For the same reason the yolo drain keeps `SKIPPED` for never-dispatched actions (MRE 03); only an actually killed command reports `INTERRUPTED`.
6. **One prompt flow, both boundaries.** Replace the two `format_interrupt_notice` emissions with a shared helper that passes `Plan interrupted (pressed \`<source>\`). How do you want to proceed?` to `ask_question` (which already renders the `--- MESSAGE from TeDDy ---` banner) using `interrupt_guard.source`, then prints `format_termination_notice("Session terminated.")` on an empty reply. That retires both the notice helper and the standalone `Interrupted by user (q). …` string.
7. **Persist before terminating.** Split `SessionLifecycleManager.finalize_turn` into report persistence and `transition_to_next_turn`, and have the interrupt path call only the persistence half; calling `finalize_turn` wholesale would fabricate a next turn for a session that is ending.
8. **Interrupt a manual action honestly.** Inject the shared `InterruptGuard` into the reviewer execution seam at the composition root and bracket the `_execute_silently` call with `enter_executing()`, so SIGINT sets the drain flag, the shell adapter kills the child and returns `interrupted=True`, and the action records `ActionStatus.INTERRUPTED` through the same end-to-end path a yolo interrupt uses.
9. **Deterministic guard against recurrence.** Add a `manual`-stage structural hook that fails on a bracketed status prefix emitted outside `ActionDispatcher` (the retired `[SKIPPED]` literal is the concrete seed), register it in `PROJECT.md`'s tooling table, and run it as its own CI quality step. Deferred to the handoff rather than added now because the final narration shape does not exist until steps 2–8 land.
