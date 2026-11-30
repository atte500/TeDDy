# Slice: Interrupt Cluster Vocabulary and Persistence
- **Status:** Completed
- **Milestone:** None (ad-hoc; no active milestone owns the skip and interrupt surfaces)
- **Depends On:** None
- **Specs:** None
- **Prototype:** None
- **Component Docs:** [ExecutionOrchestrator](../../architecture/core/services/execution_orchestrator.md), [SessionOrchestrator](../../architecture/core/services/session_orchestrator.md), [SessionLifecycleManager](../../architecture/core/services/session_lifecycle_manager.md), [SessionNotices](../../architecture/core/utils/session_notices.md), [ConsoleInteractor](../../architecture/adapters/outbound/console_interactor.md).
- **Scope Slug:** `interrupt-cluster`

## Goal
Give an interrupted run one vocabulary and one interaction: every action that never ran narrates in the canonical `{TYPE} - {description}` + `{STATUS}` shape, the run reports `INTERRUPTED`, both boundaries render the same framed `Plan interrupted (pressed \`q\`). How do you want to proceed?` message, and an interrupted plan always leaves a `report.md` so `teddy resume` cannot replay a half-executed plan.

## Context
- `ActionDispatcher.dispatch_and_execute` is the canonical narrator of a dispatched action: two `logger.info` lines (`{TYPE}{ - description}`, then the uppercase status) to stderr, silent for `MESSAGE`.
- `cli_formatter.echo_skipped_action` already renders that shape (landed in the Debugger session), but the three docstrings on the funnel still promise a "colorized warning": `console_interactor_helpers.print_skipped_action:69`, `ConsoleInteractorAdapter.notify_skipped_action:241`, `IUserInteractor.notify_skipped_action:91`.
- `execution_orchestrator._handle_aborted_execution:312` reuses executed logs, routes the remainder through `_handle_skipped_action(a, "Execution aborted by user.")`, forces `RunStatus.ABORTED`, and never calls `_emit_preexecuted_console_prelude:121` — while `_process_plan_actions:66` does. That is why a hand-executed action narrates nothing on the quit path.
- `RunStatus` (`execution_report.py`) carries both `ABORTED` and `INTERRUPTED`. `ABORTED` has exactly one producer (`_handle_aborted_execution:342`) and one consumer (`session_orchestrator._handle_aborted_session:533`), so a consumer-first widening keeps the suite green at every commit.
- `_handle_aborted_session:527` prints a bare `Plan aborted by user.`, then `ask_question("Plan aborted. How do you want to proceed?")`, whose renderer already frames the body as `--- MESSAGE from {name} ---` (`ConsoleInteractorAdapter._display_ask_header`); an empty reply returns `None`, and `execute` treats `None` as "terminate" and returns before `finalize_turn` — the only writer of `report.md`.
- `SessionLifecycleManager.finalize_turn:774` fuses persistence (format + write `report.md`, remove `EXECUTION_STARTED_MARKER`) with the transition (`transition_to_next_turn`). It is declared on no port, so splitting it is an internal refactor with no signature migration.
- `session_notices` owns `RESUME_HINT`, `format_interrupt_notice(source)` and `format_termination_notice(reason)`; `interrupt_guard.INTERRUPT_REASON` is the single drain reason and `InterruptGuard.source` records the pressed key (`None` for a genuine Ctrl+C).
- `format_interrupt_notice` is emitted from four sites in two files: `session_cli_handlers.py:624,654` (session loop) and `__main__.py:676,680` (stateless `execute`).
- `interrupt_scope` is the one bracket both boundaries already enter; `InterruptGuard.enter_executing()` marks the phase whose SIGINT sets the drain flag instead of raising.
- `textual_plan_reviewer_execution.orchestrate_execution:151` runs a hand-executed action through `_execute_silently:215` (dispatcher logger lowered to WARNING, both streams redirected) inside `anyio.to_thread.run_sync`, and its `except Exception:206` degrades every failure to `ExecutionStatus.FAILURE`. `InterruptGuard` is not injected into that seam, so the guard sits in WAITING and its handler raises `KeyboardInterrupt` instead of draining.
- Harness: `tests/harness/setup/sigint_delivery.py` records simulated presses and, in routing mode, invokes the handler installed at press time; `tests/harness/drivers/tui_driver.py` mounts the real `ReviewerApp`. A hand-executed interrupt is therefore deterministically drivable without a PTY.
- `make test` baseline at authoring: 2929 passed, 5 skipped.

## Scenarios
> As a developer running an unattended plan, I want an interrupted run to say the same thing everywhere and leave its report behind, so that I can tell what ran and resume without replaying work.

```gherkin
Given a two-action plan reviewed in the TUI where one action was hand-executed with `x`
When the user presses `q` in the reviewer
Then the hand-executed action narrates `{TYPE} - {description}` then its status
And every untouched action narrates `{TYPE} - {description}` then `SKIPPED`
And the operator sees the framed message `Plan interrupted (pressed `q`). How do you want to proceed?`
And report.md exists with run status INTERRUPTED
```

```gherkin
Given a running plan under `--yolo`
When the user presses `q` during an action
Then the drained actions narrate `{TYPE} - {description}` then `SKIPPED`
And the framed interrupt prompt is shown, not a one-line notice
```

```gherkin
Given the framed interrupt prompt is shown
When the user submits an empty reply
Then the session ends with `Session terminated. To continue the session, use `teddy resume`.`
And the turn's report.md is already persisted
```

```gherkin
Given a long-running action hand-executed in the reviewer
When the user interrupts it
Then that action records `INTERRUPTED` in the console and in report.md
And the run reports `INTERRUPTED`
```

## Edge Cases
- **Recorded key**: When the press came from the quit-key listener, the framed message names that key (`q`), because `InterruptGuard.source` was recorded before SIGINT; a genuine Ctrl+C names `Ctrl+C`.
- **No human present**: When stdin is not a terminal (pipeline/CI), no prompt is rendered, because a prompt gated on approval rather than presence hangs a pipeline; the one-line notice stays the fallback.
- **Stateless `execute` boundary**: When the interrupted run has no session loop, the framed message is an announcement rather than a question, because there is no session to proceed in.
- **Non-empty reply**: When the operator answers the framed prompt, the answer becomes the next turn's instruction, because that is the established meaning of the reply on the abort path.
- **Nothing executed**: When no action ran before the interrupt, the report still records every action as `SKIPPED` with `INTERRUPT_REASON` in `details`, because the audit trail must be complete.
- **Dual vocabulary window**: While the consumer accepts both statuses, a report carrying `ABORTED` must behave exactly like one carrying `INTERRUPTED`, because the two deliverables land separately.
- **Interrupt during a hand-executed action**: When SIGINT arrives while the reviewer's worker runs an action, the guard's EXECUTING bracket must be entered, because otherwise the handler raises into the worker and the failure is swallowed.

## Key Unknowns
- [x] [Functional] Framing of the interrupt message: Resolved by reading `ConsoleInteractorAdapter._display_ask_header`, which already renders `--- MESSAGE from {name} ---`, a blank line, the body and a spacer. Design Sensitivity: no new renderer is needed, so the deliverable only composes the message body.
- [x] [Harness] Deterministic driving of a SIGINT during a hand-executed action: Resolved by the existing `sigint_delivery` seam (routing mode invokes the handler installed at press time) plus `tui_driver`, so no PTY and no real signal are required. Design Sensitivity: the adapter deliverable is testable as an integration test without global patching.

## Impact
1. `[EXTEND]` `core/utils/session_notices.format_interrupt_prompt` — New composer beside `format_interrupt_notice`; both are consumed until deliverable 10 retires the notice.
2. `[EXTEND]` `core/services/session_lifecycle_manager.persist_report` — Public persistence half extracted from `finalize_turn`, which keeps delegating to both halves.
3. `[MIGRATE]` `core/services/execution_orchestrator._handle_aborted_execution` — Gains the prelude, the shared `INTERRUPT_REASON`, and a forced `RunStatus.INTERRUPTED`.
4. `[MIGRATE]` `core/services/session_orchestrator` — Consumer widened to both statuses, then pruned; the interrupt path persists before terminating and drives the framed prompt.
5. `[MIGRATE]` `adapters/inbound/session_cli_handlers` and `__main__` — All four `format_interrupt_notice` sites move to the one prompt flow; the stateless `execute` passes `can_continue=False` so the framed message is an announcement and the command still terminates.
6. `[MIGRATE]` `adapters/inbound/textual_plan_reviewer_execution` and `container.py` — The shared `InterruptGuard` is injected into the reviewer execution seam and brackets `_execute_silently` with `enter_executing()`.
7. `[PRUNE]` `core/utils/session_notices.format_interrupt_notice`, `RunStatus.ABORTED`, and the fabricated `"Execution aborted by user."` literal. Explicitly excluded from migration: `execution_report.md.j2`, which renders `run_summary.status.value` verbatim and needs no change; and pipeline mode, which never prompts.

## Deliverables
- [x] **Refactor** - Truth-up the three skip-narration docstrings (`print_skipped_action`, `ConsoleInteractorAdapter.notify_skipped_action`, `IUserInteractor.notify_skipped_action`) so they describe the canonical two-line narration and the debug-level reason instead of a "colorized warning".
- [x] **Core** - Call `_emit_preexecuted_console_prelude(plan)` from `_handle_aborted_execution` before the untouched actions are skipped, so a hand-executed action narrates on the reviewer-quit path exactly as it does under `_process_plan_actions`.
- [x] **Core** - Replace the fabricated `"Execution aborted by user."` literal with the shared `INTERRUPT_REASON`, migrating the reason assertion that pins the old string, so the quit path and the SIGINT drain describe one event in one vocabulary.
- [x] **Migration** - Widen `_handle_aborted_session` to accept `INTERRUPTED` alongside `ABORTED` and pin both branches, so the producer can flip without a broken consumer.
- [x] **Core** - Flip `_handle_aborted_execution` to force `RunStatus.INTERRUPTED`, keeping it an explicit producer decision rather than a value derived from an action log, and update the run-status assertions that follow it.
- [x] **Cleanup** - Retire the `ABORTED` arm and the `RunStatus.ABORTED` enum member, migrating every remaining fixture and assertion, so the console and `report.md` render one interrupt vocabulary end to end.
- [x] **Refactor** - Split `finalize_turn` into `persist_report` (format, write, clear the in-flight marker) and the next-turn transition, with `finalize_turn` delegating to both; behaviour unchanged.
- [x] **Core** - Persist the report on the interrupt path before terminating: invoke only the persistence half on an empty reply so a later `teddy resume` never replays a half-executed plan, and migrate the existing "finalize_turn not called" expectation.
- [x] **Interface** - Add the interrupt prompt contract to `core/utils/session_notices`: `format_interrupt_prompt(source)` rendering `Plan interrupted (pressed `<key>`). How do you want to proceed?`, with unit tests covering the recorded-key and Ctrl+C default branches.
- [x] **Migration** - Drive one prompt flow from all four notice sites: render `format_interrupt_prompt` through `ask_question` when a human is present, print `format_termination_notice("Session terminated.")` on an empty reply, keep the one-line notice where no human can answer, and retire `format_interrupt_notice` and its pinned tests once neither file emits it.
- [x] **Adapter** - Record `INTERRUPTED` for a hand-executed interrupt: inject the shared `InterruptGuard` into the reviewer execution seam at the composition root and bracket `_execute_silently` with `enter_executing()`, so SIGINT drains instead of raising and the killed action logs `ActionStatus.INTERRUPTED` rather than degrading to `FAILURE`.
- [x] **Env** - Add a `manual`-stage structural hook that fails on a bracketed status prefix emitted outside `ActionDispatcher`, register it in `docs/project/PROJECT.md`'s tooling table, and run it as its own CI quality step.
- [x] **Core** - Route the reviewer-quit prompt through the interrupt vocabulary: record the pressed key in `ReviewerApp.action_cancel`, carry it on `report.metadata` from `_handle_aborted_execution`, and have `_handle_aborted_session` ask `format_interrupt_prompt(source)` through `ask_question` instead of the retired `Plan aborted.` copy, so one interrupt asks exactly one question.
- [x] **Refactor** - Rename the abort-named seams to the interrupt vocabulary (`_handle_aborted_execution` to `_handle_interrupted_execution`, `_handle_aborted_session` to `_handle_interrupted_session`, plus the `abort` test names and comments) with no behaviour change.

## Implementation Notes
Recording of the handoff's step 5 (keep the run status forced, not derived): no code deliverable. The assembler only derives `INTERRUPTED` from an `ActionStatus.INTERRUPTED` log, and nothing is in flight on a reviewer quit, so the run status must stay an explicit producer decision — the session boundary needs a run-level signal to prompt at all. For the same reason the yolo drain keeps `SKIPPED` for never-dispatched actions; only an actually killed command reports `INTERRUPTED`.

### Deliverable 1 - Skip-narration docstrings

Scope held at the three predicted docstrings. A `git grep -i 'colorized warning'` across `src`, `tests` and `docs` returned only those three sites plus the case file and this slice, so no design doc needed the same correction and the deliverable required no widening. `notify_warning`'s matching phrase was left untouched because that method really does emit a one-line warning. No test was added, per the Refactor strategy: the docstrings describe the rendering `cli_formatter.echo_skipped_action` already performs, and the suite passed unchanged.

### Deliverable 2 - Prelude on the reviewer-quit path

One call added at the head of `_handle_aborted_execution`, before the loop that routes untouched actions through `handle_skipped_action`, mirroring where `_process_plan_actions` already places it. Two properties made it safe to call standalone: the prelude selects only actions that are `executed` with a log, so it cannot reorder the handler's plan-ordered log list; and it emits through the orchestrator logger (`teddy_executor.core.services.execution_orchestrator`) while the skip funnel narrates through the interactor, so the two channels do not interleave in an assertion. The new test `test_aborted_review_narrates_manually_executed_action` reuses the file's existing `caplog` pattern from `test_preexecuted_console_lines_follow_execution_sequence` rather than inventing an assertion style. The fabricated skip reason and the forced `RunStatus.ABORTED` were deliberately left untouched: they belong to deliverables 3 and 5, so this deliverable stays a single observable behaviour change.

### Deliverable 3 - One interrupt reason

`INTERRUPT_REASON` (`"Interrupted by user."`) was already imported at module scope in `execution_orchestrator.py` for the drain loop, so the Green change was a one-line literal swap with no new import. The pinned assertion moved with it and was tightened from `in` to `==`, so it now imports the single source of truth instead of holding a shadow copy of the production string and would catch a regression that appended text to the reason. A `git grep 'aborted by user'` over `src` and `tests` confirms the retired literal has no remaining site; the one hit left is `session_orchestrator.py:536`'s separate boundary line `Plan aborted by user.`, owned by the session-prompt deliverables and deliberately untouched here. The forced `RunStatus.ABORTED` also stayed in place: deliverables 4-6 own the status migration, and `test_aborted_plan_preserves_manually_executed_logs` keeps pinning it until then. The suite count is unchanged because this deliverable migrates one assertion rather than adding a test.

### Deliverable 4 - Widened interrupt consumer

`git grep 'RunStatus.ABORTED'` over `src` and `tests` confirmed the consumer is single-sited (`session_orchestrator._handle_aborted_session`) with one producer (`execution_orchestrator._handle_aborted_execution`), so the consumer-first half of the ordered migration is a two-file change. The predicate became an explicit membership test over the two names rather than a `!=` on a tuple, so deliverable 6's pruning is a visible deletion of the `ABORTED` arm instead of a rewrite of the comparison shape.

Because deliverable 4 is typed **Migration**, no new behavioural test file was written. Instead the two existing abort scenarios were parameterized over the dual-vocabulary window `(ABORTED, INTERRUPTED)` and `create_abort_report` gained a `status` parameter, so each scenario now runs twice and both statuses are proven to take the identical prompt-and-terminate path. The Red step failed for exactly the two `INTERRUPTED` cases on `ask_question` never being called, which isolated the predicate as the only gap. `test_q_cancel_message_terminal_output.py` and `test_session_termination_notices.py` stayed untouched because they pin the prompt copy and notice text that later deliverables own; their remaining hardcoded `ABORTED` fixtures move with the enum retirement.

### Deliverable 5 - Forced interrupt run status

The run status stays an explicit producer decision, never a derived one. The assembler derives `INTERRUPTED` only from an `ActionStatus.INTERRUPTED` log, and nothing is in flight on a reviewer quit, so `_handle_aborted_execution` forces the status directly; for the same reason the yolo drain keeps `SKIPPED` for never-dispatched actions, and only an actually killed command reports `INTERRUPTED`.

The Green change was the one literal, plus the `dataclasses.replace` call reflowed onto three lines. No import was added: `RunStatus` was already imported locally inside that method. Both migrated assertions are the only two sites that read a *produced* status — `test_aborted_plan_preserves_manually_executed_logs` and `test_aborted_review_writes_no_marker` — and each closes a test whose report comes from `orchestrator.execute`, so the migration moved a produced value rather than bending a fixture. The stale comment above the first assertion was rewritten to state the invariant instead of repeating the enum name, which would have gone stale again on the next vocabulary change.

The Red step isolated the gap exactly as intended: 2 failed / 15 passed, both `AssertionError: assert <RunStatus.ABORTED: 'ABORTED'> == <RunStatus.INTERRUPTED>`. The prelude-narration test introduced by deliverable 2 stayed green throughout, proving the status flip does not disturb the console path. The full suite held at 2932 passed / 5 skipped, unchanged, because this deliverable adds and removes no test.

Four `ABORTED` sites were deliberately left for deliverable 6, and each keeps working across the flip because deliverable 4 widened the consumer first: `make_abort_report` and its assertion in `test_q_cancel_message_terminal_output.py` (a fixture echo of `exec_orch.execute.return_value`, which the session boundary never rewrites), the `RunSummary(status=RunStatus.ABORTED)` input in `test_session_termination_notices.py` (a consumer input, not an output), `ABORTED_NOTICE` in that file (notice copy, unrelated to the enum), and `INTERRUPT_RUN_STATUSES` in the parameterized abort regression (the dual-vocabulary window itself). The enum member and the consumer's `ABORTED` arm retire with those four.

### Deliverable 6 - One interrupt vocabulary

Cleanup has no new test to write, so deleting the seam *was* the Red step and the existing suite was the oracle. Removing the enum member turned every remaining reference into a named failure: 3 failed / 10 errors / 2 passed, every one `AttributeError: type object 'RunStatus' has no attribute 'ABORTED'`, confined to the three files the earlier read set had classified. That is what made the survivor list empirical rather than notes-based, which mattered because the previous two deliverables each taught that a predicted blast radius was off by one file.

Three names replaced the retired ones: `create_interrupt_report` and `make_interrupt_report` took the two report helpers, and `TERMINATION_NOTICE` replaced `ABORTED_NOTICE` — that last one was notice copy rather than a status, so it was renamed for vocabulary consistency and nothing else. The consumer predicate collapsed from an explicit two-name membership test to `if report.run_summary.status != RunStatus.INTERRUPTED:`, and the comment describing the now-closed dual-vocabulary window was deleted with it, because a comment claiming a temporary window outlives the window itself.

`test_abort_handling_regression.py` parameterized its two scenarios over `(ABORTED, INTERRUPTED)` solely to prove that window, so with one member left the parameterization held a single value and asserted one path twice. Collapsing it is why the suite total drops from 2932 to 2930: each scenario still drives the real `SessionOrchestrator` through the prompt-and-guard path, so this is a consolidation rather than a coverage loss. The q-cancel fixture was the interesting migration: with `RunStatus.ABORTED` the narrowed predicate returns the report untouched, so that test now proves the predicate is the gate that selects the whole interrupt flow rather than a decoration on it.

Two follow-ups were deliberately kept out of this commit. The identifiers `_handle_aborted_execution` and `_handle_aborted_session` now name the interrupt vocabulary they produce, so a rename sweep is recorded as its own Refactor deliverable rather than bundled with a deletion. The two architecture docs this commit falsified are corrected in the As-Built pass, which is gated on the slice's last deliverable and would be rework now that deliverable 7 rewrites the session boundary's prompt copy.

### Deliverable 7 - Report persistence as its own seam

Typed **Refactor**, so no test was written and the suite was the oracle: 2930 passed / 5 skipped, identical to deliverable 6, which is what a behaviour-preserving extraction must produce. The targeted run (32 passed) covered the three lifecycle suites plus the session-orchestrator suites before the full gate.

The split exists for deliverable 8, not for readability. An interrupt that ends the session must record what ran and must **not** create a successor turn, so calling `finalize_turn` wholesale on the empty-reply path would fabricate a next turn for a dead session. `persist_report` is deliberately narrow — `plan_path` and `report` only — because the `meta.yaml` cost read and the `pruned_context` extraction are transition inputs; letting either drift into the persistence half would hand deliverable 8 a back door to transition.

Statement order is unchanged, not merely equivalent. The original body read `meta.yaml` first and wrote the report second; the extraction keeps the report write first and the meta read second inside `finalize_turn`, so no filesystem-failure window moved. Fixing that ordering would be a behaviour change, not a refactor, and it is out of scope here.

One hazard is now on record rather than left as a surprise for the next deliverable: `tests/suites/unit/core/services/test_session_primary_path_pruning.py:63` hand-writes a fake with its own `finalize_turn` signature instead of a spec'd mock, so it will not grow `persist_report` on its own, and `test_session_orchestrator_empty_message.py:86` still asserts `finalize_turn` is *not* called on an empty reply — both are deliverable 8's migrations.

`SessionLifecycleManager` gained a documented seam without gaining a design doc, which remains recorded against the As-Built pass.

### Deliverable 8 - Report persistence on the interrupt path

Typed **Core**, so the Red step added one assertion rather than migrating one: `persist_report.assert_called_once_with("session/turn1/plan.md", report)` beside the existing `finalize_turn.assert_not_called()`. It failed as a single, clean `AssertionError: Expected 'persist_report' to be called once. Called 0 times.`, with the non-empty-reply scenario green throughout — proof that the gap was one missing call and not a broken seam.

Which object to persist was decided by reading the handler, not by guessing. `_handle_aborted_session` returns `None` on an empty reply *before* its only rebuild (`replace(report, user_request=new_message)`, on the non-empty branch), so the pre-call report is already the complete audit trail. The real obstacle was `execute`'s `report = self._handle_aborted_session(...)` reassignment destroying the last handle to that object, which is why the Green change keeps `interrupted_report = report`.

Placement is persistence *before* the notice. If the write raises, the operator must not already have been told the session ended cleanly, and the notice stays the last line a user sees on the success path. The call is the narrow `persist_report(plan_path, interrupted_report)` — never `finalize_turn`, which delegates to persistence **and** transitions and would fabricate a successor turn for a session that is ending. The non-empty-reply branch is untouched: `finalize_turn` still owns persistence there, so no turn is written twice.

Two hazards recorded in earlier deliverables turned out to be non-events, and both are now settled empirically rather than by assumption. The hand-written fake in `test_session_primary_path_pruning.py` never reaches the interrupt branch because its `RecordingExecutionOrchestrator` returns `SUCCESS`, so it needs no `persist_report`. And the empty-**message** early return at the top of `execute` legitimately writes no report, because nothing has executed yet — that branch is distinct from the interrupt path, and `test_empty_message_termination.py` therefore stays untouched.

The scenario's name now states its whole contract: `test_abort_always_prompts_persists_and_guards_transition` replaces `…guards_finalize`, which described only the half that was already true.

The suite total is unchanged at 2930 passed / 5 skipped, which is the expected signature of migrating an existing scenario. As a result, a `teddy resume` on a session interrupted with an empty reply finds `report.md` and does not replay the plan.

### Deliverable 9 - Interrupt prompt contract

Typed **Interface**, so the Red step wrote contract tests against a function that did not exist. All three parameter cases failed with `AttributeError: module 'teddy_executor.core.utils.session_notices' has no attribute 'format_interrupt_prompt'. Did you mean: 'format_interrupt_notice'?` while the file's three pre-existing notice tests stayed green — proving the gap was the missing contract alone, not a fixture or import problem. The `pytest` import the parameterization needed was added in the same Red step, which is why the three cases were collected and reported individually rather than aborting the module.

The three cases come from the slice's `Edge Cases`: a recorded key (`q`), a genuine Ctrl+C (`None`), and a blank source that must fall back like an unrecorded one. The third case exists because `source or DEFAULT_INTERRUPT_KEY` is the module's established rule, and a caller passing `""` must not produce `pressed ``` .

`_resolve_interrupt_key` was extracted rather than duplicated. That rule already lived inline in `format_interrupt_notice`, so giving the new composer its own copy would have created two places where "a blank source means Ctrl+C" could drift apart. Routing both composers through the helper left the notice's output byte-identical — it stays in service until deliverable 10 retires it — while the prompt inherited the same normalization for free.

The prompt deviates from the notice in two deliberate ways, and both are pinned by exact-equality assertions rather than by negative ones. It appends **no** `RESUME_HINT`, because it is a question whose non-empty answer continues the session, whereas the hint belongs to `format_termination_notice("Session terminated.")` that deliverable 10 prints on an empty reply. And its text is a **sibling** of `INTERRUPT_REASON` rather than derived from it, because that constant words the audit-trail drain reason ("Interrupted by user.") while this composer words the question — deriving one from the other would force one event's wording into the other's register.

Forward constraint now on record: the composer emits the body only. `ConsoleInteractorAdapter._display_ask_header` already renders `--- MESSAGE from TeDDy ---` around whatever `ask_question` receives, so deliverable 10 must pass this string straight through rather than wrapping it, or the banner appears twice.

The suite moved from 2930 to 2933 passed / 5 skipped — three above baseline, matching the three new parameter cases exactly, which is the expected signature of an additive contract.

### Deliverable 10 - One interrupt flow

Typed **Migration**, so no new behavioural test file was written. The Red step extended two existing files: `test_session_loop_interrupt_wiring.py` gained a presence flag, a scripted reply, and the two branch cases (an empty reply terminates, a reply becomes the next instruction), and `test_execute_interrupt.py` gained the terminal-attached announcement case. It failed for exactly the three predicted reasons — 3 failed / 6 passed — with the acceptance case reporting `Expected 'display_message' to be called once. Called 0 times.` rather than a mock mismatch, and the three legacy interrupt assertions stayed green. That last detail was the point of the Red: it proved an injected `presence=False` reproduces the one-line notice byte for byte, so the fallback arm is safe to keep.

`handle_interrupt` lives in `adapters/inbound/cli_helpers.py`, the module both boundaries already import from. It is pure policy over three injected collaborators — guard, interactor, environment — and holds no container reference, since DI purity forbids resolving inside a helper. Its arm order is presence first, and that order is the contract: a pipeline run or a run without a terminal emits the one-line notice and returns `None`, because a prompt gated on approval rather than presence would hang an unattended run. Only then does `can_continue` matter: a boundary with no session to continue announces the composed message through `display_message` instead of asking, since a reply could not be used. A continuable interrupt asks, prints `format_termination_notice("Session terminated.")` on an empty reply, and otherwise clears both `interrupted` and the recorded `source` before returning the answer — clearing the flag without the source would mislabel a later genuine Ctrl+C as `(q)`.

A correction to my carried assumption changed the shape of the work. Both session-loop sites continue a live session, so only the stateless `execute` passes `can_continue=False`; the `except KeyboardInterrupt` arm therefore had to move **inside** `while True:` so an answered reply can re-enter `resume`. The drained-turn arm keeps its position **after** `handle_report_output`, so a drained turn's report is printed before the prompt, and the outer handler survives only as the safety net for an interrupt raised while the flow itself is asking.

The Green initially broke six tests, and the root cause was structural rather than incidental: the loop resolved `ISystemEnvironment` and `IUserInteractor` unconditionally at entry, so four replan tests and the quit-listener harness — each building a container that registers only the pre-migration ports — failed with `punq.MissingDependencyError` before a single turn ran. A port belongs where it is used: resolution moved into `_prompt_after_interrupt`, called at the three interrupt sites, which restores every non-interrupting container and keeps the two collaborating ports off the happy path. This is the invariant to preserve — never re-hoist those resolves to the loop's entry.

The same Green introduced `PLR0915` (47 > 40 statements) and `C901` (complexity 11 > 9) on `_orchestrate_session_loop`. Both were cleared honestly by extracting `_should_end_turn_loop`, which owns one coherent responsibility — "after a completed turn, does the loop end?" — and removes exactly the cost re-anchor, guard check, and pipeline-exit branches the interrupt work had added. No suppression was needed and none was added, per the quality-gate bypass policy.

Two harnesses reach the interrupt path and now inject presence explicitly, because `ContainerStub` answers an unmapped type with a bare `Mock()` whose `isatty()` is truthy — the trap that would otherwise have turned the fallback tests into prompt tests while the suite stayed green. `test_session_loop_interrupt_exit.py` was renamed to `test_drained_interrupt_ends_the_loop_when_no_human_can_answer`, because its subject genuinely changed: the slice replaced "a drain always ends the session" with "a drain with nobody to answer ends the session". Its single-turn assertion was kept, since that is what makes it the fallback pin rather than a duplicate of the continuation case.

The one-line notice **survives** despite `Impact` item 7 declaring it `[PRUNE]`. That clause was conditional — "retire `format_interrupt_notice` once neither file emits it" — and it does not hold: the shared flow's first arm is now its only emitter, required by the `No human present` edge case. The clause is recorded here as unmet rather than performed. It keeps writing to stdout with the existing yellow styling, because the loop tests assert on `captured.out`; no test pins the stateless notice to stderr, so unifying on stderr would have broken the fallback tests for no contract gain. `format_interrupt_prompt`'s forward constraint held: the composer returns the body only and `ask_question`/`display_message` supply the `--- MESSAGE from TeDDy ---` banner, so the banner appears once.

An observation worth recording for the next interrupt work: these tests report 5s `pytest-timeout` failures under xdist while `-n0` shows the real failure instantly. The `thread` timeout method terminates the worker, and the captured frames are execnet's, so a timeout in this area should always be re-run with `-n0` before being treated as a hang.

The suite moved from 2933 to 2936 passed / 5 skipped — three above the previous total, matching the three new cases exactly — with `ruff` clean on all three touched modules.

- **Deliverable 11 (Adapter): a hand-executed interrupt records `INTERRUPTED`.** `orchestrate_execution` resolves `getattr(app, "_interrupt_guard", None)` and pairs `enter_executing()` with `contextlib.nullcontext()`, so a single expression brackets the dispatch while a caller that injects no guard keeps the previous behaviour byte for byte — all ~31 `ReviewerApp(...)` construction sites plus the stamping test's `SimpleNamespace` double.
- **Why the bracket sits on the main thread.** The dispatch runs through `anyio.to_thread.run_sync` and SIGINT is delivered to the main thread, so `enter_executing()` must have set `_executing` before the worker begins polling; the shell adapter then kills the child and returns `interrupted=True`, which the dispatcher maps to `ActionStatus.INTERRUPTED`.
- **What the Red actually proved.** Pre-fix, a press during a manual execution escaped `orchestrate_execution` as `KeyboardInterrupt` — its handler is `except Exception`, which cannot catch `BaseException` — so `action.executed` stayed `False` and no `ActionLog` was written at all. The case file's "degrades to `FAILURE`" was therefore imprecise. The test converts that escape into `pytest.fail(...)` because an uncaught `KeyboardInterrupt` aborts the whole pytest session instead of failing one case.
- **The wiring is additive, not breaking.** `interrupt_guard: Optional[InterruptGuard] = None` trails both `TextualPlanReviewer.__init__` and `ReviewerApp.__init__`, `_run_app` passes it through, and `registries/reviewer.tui_factory` resolves it from the container — the same memoized singleton `ExecutionOrchestrator` already receives, so the reviewer brackets the very guard whose handler the boundary installed.
- **Known gap, deliberately out of scope.** `ExecutionStatus` (node state) has no `INTERRUPTED` member, so the action tree still renders `FAILURE` for an interrupted manual action while its `ActionLog.status` reads `INTERRUPTED`. Widening the node enum would ripple through the TUI's status rendering and was not part of this deliverable.
- **Evidence.** Targeted run `4 passed` (the new interrupt case plus the stamping and echo execution siblings); reviewer constructor plus execution suites `15 passed`; full suite `2937 passed, 5 skipped` (2936 + 1); `ruff check --fix` and `ruff format` clean on the four touched modules and the new test.
- **Deliverable 12 (Env): a bracketed status prefix is a structural failure.** `.githooks/check_bracketed_status_prefix.py` AST-scans non-docstring string constants under `src/` for `[SUCCESS]`, `[FAILURE]`, `[SKIPPED]`, `[PENDING]`, `[INTERRUPTED]`, `[VALIDATION_FAILED]` and the retired `[ABORTED]`/`[ABORT]` spellings, so the fused one-liner cannot return.
- **Why AST and not a line scan.** A line-oriented matcher would false-positive on any docstring that legitimately names the retired shape — including this slice's own notes and the hook's own module docstring — and would miss the original defect, which spanned three lines across a multi-line `typer.secho(...)` call.
- **No module is exempt, `ActionDispatcher` included.** The canonical narrator logs the status unbracketed on its own line, so an exemption would be dead logic guarding a shape it never produces; the rule is literal-shaped and exempts nobody.
- **The vocabulary is mirrored, never imported.** `check_money_rendering.py` set the precedent with a written rationale, so the gate stays a standalone script: `VALIDATION_FAILED` first so it cannot be shadowed, and the retired spellings kept as revert signals.
- **`main()` gates on the `src/teddy_executor/` fragment**, not `startswith("src/")`, because the acceptance case hands it an absolute temporary path — a gate that silently scans nothing is worse than no gate.
- **Registration follows the documented split.** A `manual`-stage `.pre-commit-config.yaml` entry (`files: ^src/`, `types: [python]`, the `# CI-only: repository-wide structural check.` comment), its own `.github/workflows/ci.yml` step (`Structural Check (bracketed status prefixes)`, since `pre-commit run` accepts one hook id per invocation), and a `PROJECT.md` tooling row.
- **Evidence.** Rule suite `11 passed` (was 11 `FileNotFoundError` errors); the gate over every tracked `src/` module exits 0 with no output; `uv run pre-commit run check-bracketed-status-prefix --all-files --hook-stage manual` reports `Passed`; full suite `2948 passed, 5 skipped` (2937 + 11); `ruff format` and `ruff check` clean on both new files after the suite was reformatted in write mode.
- **Correction to a prediction.** The combined hook-suite run is `19 passed`, not the 20 predicted: the sibling tolerated-traceback suite carries eight cases, so 11 + 8. No case went missing.

### Deliverable 13 - One interrupt, one question

The deliverable existed because deliverable 10 moved the four `format_interrupt_notice` sites but left the reviewer-quit surface speaking the retired copy. `_handle_aborted_session` now asks `format_interrupt_prompt(report.metadata.get("interrupt_source"))`, and the bare `Plan aborted by user.` secho retired with it: `ask_question` already renders `--- MESSAGE from TeDDy ---`, so the banner appears once and the composer supplies the body only, exactly as deliverable 9's forward constraint required.

The ownership rule needed a discriminator that is not the source label. Both owners can record `q` — `_record_quit_source` does so for the quit-key listener on the yolo path, and `ReviewerApp.action_cancel` now does so for the reviewer — so the label cannot say who should ask. What separates them is whether a command was actually killed: the assembler derives `RunStatus.INTERRUPTED` from an `ActionStatus.INTERRUPTED` log (`execution_report_assembler.py:59`), which only a killed child produces, and on a reviewer quit nothing was in flight. The handler therefore returns untouched when any log reports `INTERRUPTED`, leaving the session loop's `guard.interrupted` gate as the single asker. Without that guard a yolo interrupt whose in-flight command was killed would be asked about twice for one press.

The pressed key travels on `report.metadata["interrupt_source"]` and is consumed at its producer. `interrupt_scope` clears the guard's source on ENTRY only, so a recorded `q` survives for the rest of the mounted scope and would label a later genuine Ctrl+C as `(q)`; `_handle_aborted_execution` therefore stamps `plan.metadata` and calls `clear_source()` in the same step. `report.metadata` and `plan.metadata` are the same mutable dict because the assembler passes it by reference, so the stamp is report-visible without a second write — and the write precedes `assemble`, which is why the key is present when the consumer reads it.

`ReviewerApp.action_cancel` records `q` because `q` is its only binding: `BINDINGS` carries `("q", "cancel", "Quit")` and nothing else routes to `cancel`, so the recorded key states what the operator pressed instead of letting `_resolve_interrupt_key` default to Ctrl+C.

The Red step failed for exactly the two designed reasons on a real handler: `AssertionError: expected call not found. Expected: ask_question('Plan interrupted (pressed \`q\`). How do you want to proceed?') Actual: ask_question('Plan aborted. How do you want to proceed?')`, plus an unexpected `ask_question` on the killed-action report. No collection error, so the fixture seam was right on the first attempt.

That seam is the harness's `mock_user_interactor`, which returns `register_mock(container, IUserInteractor)`. The two new cases therefore add no bare `MagicMock` and no `TID251` suppression, so this deliverable does not widen the milestone-05 debt `test_q_cancel_message_terminal_output.py` carries. `SessionOrchestrator` gained no constructor collaborator and imports only `core.utils.session_notices`, so the hexagonal boundary holds: `handle_interrupt` lives in the adapter layer and stays unimported from core.

The suite moved from 2948 to 2950 passed / 5 skipped — two above baseline for the two new cases exactly — and the three pre-existing suites driving this seam stayed green (12 tests with the new module), because none of their fixtures carries a killed-action log and the ownership rule therefore changed no existing expectation.

One naming follow-up is deliberately out of this commit: `_handle_aborted_session` now names the interrupt vocabulary it produces, so the rename sweep lands as deliverable 14 rather than riding along on a behaviour change.

### Deliverable 14 - One interrupt vocabulary

The sweep ran as asserted string substitutions rather than as two dozen hand-written edits, because `str.replace` silently no-ops on a wrong inventory: each pair carried its counted occurrence and the script exited non-zero on any mismatch, so "did I catch them all" became a failure instead of a hope. It also ran **before** the module `MOVE`, deliberately — the script targets the module's current path, so a failed count aborts ahead of any rename. The run reported `rewrote 7 files` against the six the plan predicted: the inventory was seven all along (two production modules, five test modules) and the prediction miscounted, not the script.

Twenty-eight replacements landed in three shapes. Identifiers: six production sites (`execution_orchestrator.py`'s definition and call, `session_orchestrator.py`'s definition and call) and seven test sites (five in `test_q_cancel_message_terminal_output.py`, two in `test_session_interrupt_prompt.py`). Prose: `execution_orchestrator.py`'s stale docstring plus `session_orchestrator.py`'s three comment lines and its docstring, all still saying "aborted" about handlers that produce `INTERRUPTED`. Names: seven test functions and the test module itself.

Two "abort" senses stayed untouched because they name a different event: `test_teddy_start_aborts_on_empty_message_in_non_interactive_yes` and `test_prompt_for_api_key_abort_persists_nothing_without_raising` are about `typer.Abort` and an aborted setup prompt, not an interrupted run. Renaming them would have been scope creep over a Refactor.

Evidence: a case-insensitive `abort` grep over the seven touched files exits 0 with no output; `ruff format` left all seven unchanged and `ruff check --fix` passed; the six suites driving the renamed seams report `29 passed`; the full suite reports `2950 passed, 5 skipped`, identical to deliverable 13 — the signature of a rename, which moves node ids without adding or removing a case.

Rename map, kept because the earlier Implementation Notes and the Debugger case file legitimately record the pre-rename names:

- `_handle_aborted_execution` → `_handle_interrupted_execution`
- `_handle_aborted_session` → `_handle_interrupted_session`
- `test_abort_always_prompts_persists_and_guards_transition` → `test_interrupt_always_prompts_persists_and_guards_transition`
- `test_abort_with_new_message_continues_session` → `test_interrupt_with_new_message_continues_session`
- `test_aborted_plan_preserves_manually_executed_logs` → `test_interrupted_plan_preserves_manually_executed_logs`
- `test_aborted_review_narrates_manually_executed_action` → `test_interrupted_review_narrates_manually_executed_action`
- `test_aborted_review_writes_no_marker` → `test_interrupted_review_writes_no_marker`
- `test_q_abort_message_printed_to_terminal` → `test_q_interrupt_message_printed_to_terminal`
- `test_q_abort_message_appears_in_report_metadata` → `test_q_interrupt_message_appears_in_report_metadata`
- `test_abort_handling_regression.py` → `test_interrupt_handling_regression.py`

The slice's earlier notes and the case file keep their old spellings on purpose: they are the record of the state those deliverables found, and rewriting them would claim the vocabulary was already unified. What must not stay stale is a **contract** claim, which is why the architecture docs this slice falsified are corrected in the As-Built pass that closes it.

### As-Built Update

Closing the slice required correcting the contracts the implementation falsified and registering the two components it touched that the Component Map never listed.

**Contracts corrected.** `execution_report.md` no longer enumerates `RunStatus.ABORTED`; `execution_orchestrator.md` names `_handle_interrupted_execution` and states that an interrupt returns an `INTERRUPTED` report and writes no marker; `session_orchestrator.md` describes `IUserInteractor` as prompting on an interrupt rather than an abort; and `user_interactor.md` no longer claims a one-line `[SKIPPED] {type}: {reason}` rendering, which the canonical two-line narration retired. Two additions carry knowledge that previously existed only in this slice: `interrupt_source_is_consumed_once` on the producer, `interrupt_prompt_ownership` and `interrupt_persistence` on the consumer, and the `report.metadata["interrupt_source"]` data contract on both.

**Components registered.** `session_lifecycle_manager.md` and `session_notices.md` were authored from the component template and linked from the Component Map. The lifecycle manager had no page because it was never registered as a component at all, and its edge direction came from source rather than from sibling prose, which described it as driving `SessionOrchestrator` when the orchestrator in fact delegates to it. `markdown_report_formatter.md` claimed the service "has no component doc yet"; that sentence retired with the page.

**System laws added.** The bracketed-status-prefix hook had a `PROJECT.md` tooling row and its own CI step but no decision entry, so it now sits beside its money and traceback siblings. The interrupt vocabulary is recorded as its own law, because no single component page states that one status, one skip shape, one prompt, and one persistence rule all describe one event.

**Known gaps carried forward.** `ExecutionStatus`, the reviewer's node state, has no `INTERRUPTED` member, so an interrupted manual action renders `FAILURE` in the tree while its `ActionLog` records `INTERRUPTED`. `_handle_interrupted_session` prompts without gating on User Presence, so a pipeline run that derives `INTERRUPTED` could reach `ask_question`; presence gating is milestone 05's subject, so it is recorded rather than fixed here.


## Verification
1. **Reviewer quit leaves a report:**
   Run `teddy start -a developer -m ""` on a plan with two actions, hand-execute one with `x`, then press `q`.
   Verify the hand-executed action narrates `{TYPE} - {description}` with its status, untouched actions narrate `{TYPE} - {description}` then `SKIPPED`, and the framed message `Plan interrupted (pressed `q`). How do you want to proceed?` appears.
2. **Empty reply terminates cleanly:**
   At the framed prompt, submit an empty reply.
   Verify `Session terminated. To continue the session, use `teddy resume`.` is printed and that the turn's `report.md` exists with `INTERRUPTED` in its run summary.
3. **Non-interactive fallback:**
   Run `teddy start --pipeline -m "<task>"` and interrupt it.
   Verify no prompt is rendered and a single-line interrupt notice is printed instead.
4. **Manual action interrupt:**
   Hand-execute a long-running `EXECUTE` action with `x`, then press `q`.
   Verify that action is recorded as `INTERRUPTED` both in the console narration and in `report.md`.
