# Slice: Quit-Without-Trace Report Gate
- **Status:** Completed
- **Milestone:** None (ad-hoc)
- **Depends On:** None
- **Specs:** None
- **Prototype:** None
- **Component Docs:** [SessionOrchestrator](/docs/architecture/core/services/session_orchestrator.md), [ExecutionReport](/docs/architecture/core/domain/execution_report.md)
- **Scope Slug:** `quit-gate`

## Goal
On the interrupt path, a turn is recorded when an action ran or when the operator answered the prompt to continue. A quit that executed nothing and was declined must therefore leave its turn un-finalized, so `teddy resume` re-presents the reviewed plan instead of consuming the turn with an empty report, while a quit that ran an action, or that the operator answered with a reply, keeps its audit record. The law is scoped to that path: a normally finished run, a validation failure, and a replied interrupt each record themselves through transitions this slice leaves untouched. The law covers both interrupt entry points — a reviewer quit and an unattended drain — and the one prompt it still asks gates on User Presence, so a run with no terminal attached terminates with a notice instead of blocking on a question nobody can answer.

## Context
- **One branch, one producer, two arms.** `SessionOrchestrator.execute` is the only site that persists a terminating interrupt, and it resolves into two arms. The **reply arm** hands a non-empty reply back as an updated report and calls `finalize_turn`, which persists the report unconditionally — so a turn where nothing ran is still recorded when the operator chose to continue. The **decline arm** is the one this slice gates: `_handle_interrupted_session` (`session_orchestrator.py:543`) returns `None` for an empty reply, and the branch currently calls `SessionLifecycleManager.persist_report` and ends the session without a successor.
- **The cutoff is structural, not a second predicate on the reply arm.** `_handle_interrupted_session` returns `None` only for an empty reply, and short-circuits to `finalize_turn` whenever `run_summary.status` is not `RunStatus.INTERRUPTED` or any log is `ActionStatus.INTERRUPTED`. The decline arm is therefore reached exactly when no child was killed and the operator answered nothing, leaving one fact to test there: whether anything executed. A reply needs no predicate, because it records itself.
- **`persist_report` fuses exactly two duties.** `session_lifecycle_manager.py:774` formats and writes `report.md` (`:784-787`), then removes `EXECUTION_STARTED_MARKER` when present (`:796-798`). It preserves no context and prunes nothing, so splitting it is lossless and `finalize_turn` keeps its exact behaviour.
- **Marker timing keeps the split safe.** `ExecutionOrchestrator` writes `execution.started` (`execution_orchestrator.py:369`) only after pre-flight validation and the interactive review, so a reviewer quit leaves neither a report nor a marker.
- **Resume keys on `report.md`.** `get_session_state` returns `COMPLETE_TURN` when `report.md` exists, `PENDING_PLAN` when only `plan.md` exists, and `EMPTY` otherwise.
- **`PENDING_PLAN` already re-executes.** With no `awaiting_reply` flag and no marker, the state tree falls through to `orchestrator.execute(plan_path=...)`, which re-validates, re-reviews, and runs the existing plan — pinned by `tests/suites/unit/core/services/test_session_lifecycle_pending_plan_non_communication_resume.py`.
- **A live marker would defeat the gate.** A leftover `execution.started` routes the same state into `_marked_interrupted_plan` → `_recover_interrupted_turn`, which synthesizes an `INTERRUPTED` report and finalizes the turn. Marker clearing therefore stays unconditional while only the write becomes conditional.
- **"Nothing executed" reads from existing fields.** `ActionStatus` carries `SUCCESS`, `FAILURE`, `SKIPPED`, `PENDING`, and `INTERRUPTED` (`core/domain/models/execution_report.py:19`), and `ExecutionReport` is a frozen dataclass exposing `action_logs` and `run_summary`. A skip or a pending entry is the absence of execution; a success, a failure, or an interrupted child is execution with an outcome.
- **A manual execution survives on the plan, so the gate already sees it.** The reviewer holds a real `ActionDispatcher`, and its execute key runs the highlighted action through `orchestrate_execution`, which records the pair `action.executed, action.action_log = True, log` (`textual_plan_reviewer_execution.py:201`) on the caller's own plan (`ActionData.executed` and `ActionData.action_log`, `plan.py:41,43`). A quit then builds its report through `_handle_interrupted_execution` (`execution_orchestrator.py:311`), which replays each executed action's own log and appends a skip log only for the rest, rewriting just the run summary to `INTERRUPTED` (`:354`). A hand-executed action therefore arrives at the decline arm carrying its real status, so "did anything execute" answers yes for the right reason and no second predicate input is needed.
- **Operator text is not persisted (decision A2).** The reviewer binds the caller's own plan (`textual_plan_reviewer_app.py:119`) and `action_cancel` harvests the message-key text into `plan.metadata["user_request"]` in memory only — `_finalize_user_message` writes to no file and no turn metadata records it. Declining the continuation therefore discards that annotation along with the review, which is intended: an unconfirmed annotation is a draft, and cancelling a dialog discards its draft.
- **The reply supersedes the annotation in one section (decision B2).** `_handle_interrupted_session` writes the reply into `report.metadata["user_request"]`, rebuilds the report with `replace(report, user_request=new_message)`, and the template renders exactly one `## User Request` block gated on `report.user_request` (`execution_report.md.j2:345`). No new report field and no new section are introduced.
- **The trailing `user_request` write is a no-op and is removed.** `ExecutionReportAssembler.assemble` builds the report with `metadata=data.plan.metadata` (`execution_report_assembler.py:40`), so `report.metadata` *is* the plan's own dict: the frozen dataclass freezes the reference, not the mapping. `_handle_interrupted_session` writes the reply into that dict at `:563`, rebuilds the immutable field at `:565`, and re-assigns the same key and value on the same object at `:568`, so the last statement changes nothing. `:563` stays, because `_print_user_message` (`session_orchestrator.py:167`) and the reviewer's message-key editor both read `plan.metadata["user_request"]`.
- **Two tests depend on the trailing write, one directly and one through a consumer.** `test_interrupt_handling_regression.py:134` asserts `mock_plan.metadata["user_request"]` after a mocked `run_plan.execute`, so the assembler never runs and the fake report's metadata is a separate dict. `test_q_cancel_message_terminal_output.py` hand-builds the same unrepresentative shape and reaches the line only indirectly, through `_print_user_message` reading the plan's annotation for its console echo, which is why grepping for assertions on `user_request` found only the first. Retargeting the direct assertion unblocks the deletion; binding the second test's double to the plan's own mapping restores it on the contract production actually has, since no production path hands `_handle_interrupted_session` a report with a copied mapping.
- **The command-line instruction is already durable.** `planning_service.py:84` records the resolved instruction in the turn's `meta.yaml` at planning time, so skipping the report discards no `-m` instruction for a freshly planned turn. A resumed pending turn runs no planning step, so an `-m` supplied there is not persisted — accepted under A2 and stated in Edge Cases.
- **Answering the prompt is itself an auditable outcome.** A non-empty reply finalizes the turn through `finalize_turn` → `persist_report` and supersedes any harvested text, so a turn where nothing ran but the operator chose to continue carries `report.md` all the same. The predicate this slice introduces never applies to that arm.
- **Cost cannot double-count.** `_persist_next_meta` derives the successor's cumulative spend from the reused turn's `cumulative_cost + turn_cost`, and a re-execution never re-plans, so neither input is added twice. The reused turn's `meta.yaml` keeps its recorded planning cost whether or not a report is written.
- **The termination notice stays unchanged.** `format_termination_notice("Session terminated.")` already ends with `RESUME_HINT`, which states the actionable truth without implying a re-plan; a second sentence for the skipped-report case would split one vocabulary across two surfaces.
- **Ordering against [07-05](./07-05-resume-state-truth.md).** That slice rewrites the `PENDING_PLAN` verdict tree around a recorded `awaiting_reply` flag. This slice changes when `report.md` exists — that tree's first input — so this slice lands first and 07-05 re-runs its cases against a turn that may now be pending without a marker.
- **A yolo drain that executed nothing already reaches the same decline arm.** `SessionOrchestrator.execute` routes every session report through the `elif is_session and plan_path` arm, and `_handle_interrupted_session` stays silent only when a log is `ActionStatus.INTERRUPTED` — that is, only when a child was actually killed. A drain interrupted before any action dispatched leaves every remaining action skipped, carries no `INTERRUPTED` log, and so asks here and resolves through the identical decline arm a reviewer quit reaches. The single predicate therefore covers both entry points, and parity costs a test rather than a moved prompt.
- **A killed-child drain takes a different door.** When a command dies mid-flight its `INTERRUPTED` log makes the handler return the report unchanged, so `finalize_turn` records it without consulting the predicate — correct, because a killed child is execution with an outcome.
- **The drain's marker makes the unconditional clear doubly load-bearing.** A yolo drain has already written `execution.started`, unlike a reviewer quit which interrupts before review, so a skip arm that failed to clear it would send resume into `_recover_interrupted_turn`, which finalizes the turn the gate just left open.
- **The interrupt prompt is the one prompt left ungated on presence.** `handle_interrupt` (`cli_helpers.py`) prints the notice and returns early when `pipeline or not system_env.isatty()`, exactly as the Prompt law requires, but `_handle_interrupted_session` calls `ask_question` unconditionally. It is genuinely reachable with no terminal attached: a pipeline or redirected run interrupted before dispatch carries no `INTERRUPTED` log, so it reaches a question nobody can answer.
- **Presence is injectable without a new port.** `ISystemEnvironment` is registered in the container and already reaches core services as an ordinary injected port: the `SessionPorts` group resolved at `container.py:415` carries it, and the reviewer registry injects it the same way (`registries/reviewer.py:32`). `SessionOrchestrator` is built at `container.py:429` from resolved ports, so the gate costs one defaulted constructor parameter — the shared `_orchestrator` factory in `test_session_interrupt_prompt.py` constructs the orchestrator with every port `None`, and a required argument would force a migration unrelated to this law.
- **Explicit exclusion: a run terminated by a killed command.** `_handle_interrupted_session` short-circuits on an `ActionStatus.INTERRUPTED` log and the session loop owns that question, so this branch is never reached.
- **Explicit exclusion: the stateless run.** The branch is gated on `is_session and plan_path`, so a stateless execution persists no turn report at all.

## Scenarios

> As an operator who quit without running anything, I want resume to offer the plan again.

```gherkin
Given a session turn whose plan was reviewed and never executed
When the operator presses quit and declines to continue
Then the turn keeps plan.md and gains no report.md
And the in-flight marker is cleared
And resume resolves the turn as pending and re-presents the plan
```

> As an operator who quit after some work ran, I want the audit record kept.

```gherkin
Given a session turn in which at least one action ran
When the operator presses quit and declines to continue
Then report.md records what ran
And the in-flight marker is cleared
And resume continues from a completed turn
```

> As an operator who annotated the plan and then quit, I want the annotation to behave as a draft.

```gherkin
Given a session turn whose plan is under review
When the operator writes an instruction with the message key and then presses quit
And declines to continue
Then the turn keeps plan.md and gains no report.md
And resume re-presents the plan without the discarded annotation
```

> As an operator who quit and then chose to continue, I want the continuation recorded.

```gherkin
Given a session turn whose plan was reviewed and never executed
When the operator presses quit and answers the prompt to continue
Then report.md is written even though nothing ran
And it records that reply as its single user request
And the turn finalizes with a successor turn
```

> As an operator running unattended who interrupted before anything ran, I want the same outcome as a reviewer quit.

```gherkin
Given a yolo session turn whose plan was approved and no action dispatched
When the operator interrupts and declines to continue
Then the turn keeps plan.md and gains no report.md
And no successor turn is created
And resume re-presents the plan
```

> As an operator driving a run with no terminal attached, I do not want a prompt.

```gherkin
Given a session turn interrupted with nothing killed
When no terminal is attached
Then the interrupt notice is printed instead of a question
And the turn is gated exactly as a declined quit
```

## Edge Cases
- **Nothing ran**: If no log counts as execution, then no report is written, because the reviewed plan is the whole record of the attempt.
- **Empty log list**: If the report carries no action logs at all, then the turn counts as having executed nothing, because a reviewer quit produces that report before dispatch.
- **All skipped**: If every log is skipped, then nothing executed, because a skip is the absence of execution rather than a record of it.
- **Pending log**: If a log is pending, then nothing executed, because pending means resolved without dispatch.
- **Successful action**: If any log is a success, then the report is written, because the workspace may have changed.
- **Failed action**: If any log is a failure, then the report is written, because a failure is execution with an outcome the operator must see.
- **Killed command**: If any log is interrupted, then the report is written, because the shell adapter killed a child that had already run.
- **Manually executed action**: If the operator ran an action with the reviewer's execute key and then quit declining to continue, then the report is written, because the quit path replays that action's own log and the workspace has already changed.
- **Partial manual execution**: If only some actions ran by hand, then the report records those by their real status and the untouched ones as skipped on interruption, because the quit path narrates what actually ran before it skips the rest.
- **Reply given**: If the operator answers the prompt, then the report is written even when no action ran, because choosing to proceed is the outcome being recorded, and the reply supersedes any harvested annotation.
- **Aliased metadata**: If the reply is recorded on the interrupt path, then one mapping carries it for both surfaces, because the assembler binds the report's metadata to the plan's own dict and the rendered field is rebuilt separately with `replace(...)`.
- **Annotation then decline**: If the operator typed at the message key and then declined, then no report is written and the annotation is discarded with the review, because an unconfirmed annotation is a draft rather than an audit event.
- **Annotation then reply**: If the operator typed at the message key and then answered the prompt, then the single user request section carries the reply, because a newer explicit decision supersedes a draft annotation.
- **Marker present**: If the interrupted execution wrote the in-flight marker, then it is removed on both arms, because a live marker routes resume into hard-kill recovery.
- **Marker absent**: If the reviewer quit before the marker existed, then clearing is a no-op, because the primitive is idempotent and absent-tolerant.
- **Resume-supplied instruction**: If an instruction is supplied on resume of a pending turn and that turn is then abandoned by an unexecuted quit, then it is not persisted, because a re-executed pending plan runs no planning step and this slice records no operator text.
- **Deselected run**: If the operator deselects every action in the reviewer and approves, then the run finishes as skipped and finalizes normally, because the gate applies only to an interrupted run terminated by an empty reply.
- **Stateless run**: If the run is not a session, then the branch is unreachable, because persistence is gated on a session turn path.
- **Pipeline run**: If a pipeline run is interrupted before any action dispatched, then the notice replaces the question and the decline gate applies, because a pipeline run has no operator to answer but still terminates a turn.
- **Repeated quit**: If the operator resumes and quits again without running anything, then the same gate applies again, because the rule is a function of the turn's state rather than of an attempt count.
- **Yolo drain**: If an unattended run is interrupted before any action dispatches, then the turn is not consumed, because the drain leaves no `INTERRUPTED` log and therefore reaches the same decline arm a reviewer quit reaches.
- **Killed child in a drain**: If the interrupt killed a running command, then the report is written without consulting the predicate, because the killed log hands the report straight to `finalize_turn`.
- **Uncleared drain marker**: If a gated drain left `execution.started` behind, then resume would route into hard-kill recovery and finalize the turn, because the marker outranks a pending plan in the verdict tree.
- **No terminal attached**: If the interrupt prompt would fire with no terminal attached, then the notice is printed and the turn is gated as a declined quit, because every prompt gates on User Presence rather than on plan approval.
- **Terminal attached**: If a terminal is attached, then the question is asked exactly once, because presence restores the interactive path without changing which arm records the turn.

## Key Unknowns
None. Every unknown the request raised was resolved against primary code: the gate site and its single producer, the structural cutoff that leaves one predicate to test, `persist_report`'s exact two duties, the marker's write timing and fate, the resume discriminator, the re-execute branch's semantics, the cost arithmetic, the two product decisions the user settled as A2 and B2, the unattended drain's admission to that same decline arm, and presence injection at the composition root.

## Impact
1. `[NEW]` `ExecutionReport.has_executed_action` — one named predicate over the action logs covering success, failure, and interruption, so the gate and its tests read one concept instead of re-deriving a status set.
2. `[NEW]` `SessionLifecycleManager.clear_execution_marker` — idempotent, absent-tolerant removal of the in-flight marker, so the skip arm clears without writing a report.
3. `[MIGRATE]` `SessionLifecycleManager.persist_report` — compose the existing write with the new primitive, keeping its one-behaviour contract while its docstring stops claiming the report is the turn's whole legacy.
4. `[MIGRATE]` `SessionOrchestrator.execute` — the decline arm resolves on the predicate: `persist_report` when the report has an executed action, `clear_execution_marker` otherwise. The reply arm stays exactly as it is, because `finalize_turn` already records it.
5. `[MIGRATE]` `SessionOrchestrator.__init__` — accept the presence capability as a defaulted injected port, so every existing constructor call keeps working and the gate reads one capability instead of a threaded boolean.
6. `[MIGRATE]` `SessionOrchestrator._handle_interrupted_session` — gate the single `ask_question` on that capability, printing the interrupt notice and returning `None` when nobody can answer, mirroring `handle_interrupt`'s existing early return.
7. `[MIGRATE]` `tests/suites/unit/core/services/test_interrupt_handling_regression.py` — the all-skipped persist case becomes the skip arm, and a new executed-log case pins the keep arm; its orchestrator fixture gains the presence double.
8. `[MIGRATE]` `tests/suites/unit/core/services/test_interrupt_handling_regression.py:134` — retarget the reply assertion from the mocked plan's metadata to the returned report's metadata, because the assembler aliases the report's metadata to the plan's in production while the mocked `run_plan.execute` hands back a separate dict.
9. `[MIGRATE]` `tests/suites/unit/core/services/test_session_interrupt_prompt.py` — the shared `_orchestrator` factory gains the presence double and both branches are exercised, per the Terminal & Environmental Gates law, since a `CliRunner` stream is not a terminal.
10. `[NEW]` Test cases: a resume round-trip proving a gated quit re-executes the existing plan, an annotation-then-decline case, an annotation-then-reply case asserting a single user request section carrying the reply, a hand-executed-then-quit case proving a plan action already run inside the reviewer keeps the report, an unattended-drain case proving parity, and a no-presence case proving the notice replaces the question.
11. `[MIGRATE]` `docs/architecture/ARCHITECTURE.md` — the Interrupt Vocabulary law, which currently states that an ending interrupt always persists the report.
12. `[MIGRATE]` `docs/architecture/core/services/session_orchestrator.md` and `docs/architecture/core/domain/execution_report.md` — the single-predicate gate, the marker rule, the new predicate, and the presence gate on the interrupt prompt.
13. `[PRUNE]` `SessionOrchestrator._handle_interrupted_session` — remove the trailing `plan.metadata["user_request"] = new_message`, dead once the aliased write carries the value and the retargeted assertion proves it; `persist_report` keeps both its callers and no call site of it is removed.

## Deliverables
- [x] **Interface** - Add `ExecutionReport.has_executed_action` and `SessionLifecycleManager.clear_execution_marker`, documenting that the predicate counts success, failure, and interruption, and that clearing is idempotent and absent-tolerant.
- [x] **Harness** - Extend the interrupt-report helper so a case can build a report with executed logs as readily as one with skipped logs, and give the interrupt tests a presence double so both the terminal and terminal-less branches are drivable without global patching, since a `CliRunner` stream is never a terminal.
- [x] **Core** - Gate the decline arm on the single predicate: clear the marker when nothing executed, write the report when an action did, and leave the reply arm untouched because `finalize_turn` already records it. Gate the interrupt prompt on injected presence so a run with no terminal attached prints the notice and resolves as a declined quit instead of asking.
- [x] **Migration** - Recompose `persist_report` from the new primitive, correct its docstring so it no longer claims the report is the turn's whole legacy, and migrate the pinned all-skipped persist case into the skip arm. Add the defaulted presence port to `SessionOrchestrator` and thread it into both interrupt test factories. Retarget the reply assertion to the returned report's metadata, then delete the trailing `plan.metadata["user_request"]` assignment whose value the aliased write already carries.
- [x] **Cleanup** - Rewrite the Interrupt Vocabulary law, record the single-predicate gate, the marker rule and the presence gate on the two component pages, restate the predicate on the `ExecutionReport` page, and state on the `SessionOrchestrator` page that the reply reaches the plan's annotation through the assembler's aliased metadata rather than a second write.
- [x] **Verification follow-up** - Pin the two product decisions Impact 10 promised but never covered — annotation-then-decline writes nothing, and annotation-then-reply supersedes the draft on the one shared mapping — and correct the notice-ownership claim in the law and the `interrupt_presence_gate` invariant, since the handler asks nothing while the adapter's `handle_interrupt` prints the interrupt notice and the decline arm prints the termination notice.

## Implementation Notes
- **Interface (deliverable 1) landed.** `ExecutionReport.has_executed_action` is a property over one module-level `_EXECUTED_ACTION_STATUSES` frozenset (`SUCCESS`, `FAILURE`, `INTERRUPTED`), so the gate and its tests read one named vocabulary instead of each restating a status set; an empty log list and an all-skipped list both answer `False` without a special case, because `any()` over an absent, skipped, or pending log list is simply `False`.
- **The marker path literal now lives once.** `SessionLifecycleManager.clear_execution_marker(plan_path)` removes the marker when present and tolerates its absence, which satisfies the present, absent, and twice-called cases in one shape. Both it and `persist_report` derive the path through the new `_execution_marker_path`, so `persist_report`'s observable behaviour is byte-identical: same path string, same guarded removal AFTER the report write, with the ordering still pinned by the two pre-existing finalization tests.
- **Interface test homes.** The predicate's contract test lives in `tests/suites/unit/core/domain/models/test_execution_report.py`, parametrized over all five `ActionStatus` members plus the empty-log, all-unexecuted, and one-executed-among-skipped lists. The primitive's tests extend `tests/suites/unit/core/services/test_session_lifecycle_marker_cleanup.py`, reusing the sanctioned `path_exists_marker_present` / `path_exists_marker_absent` / `to_posix_path` helpers rather than hand-rolled side effects. Global suite at this commit: 3106 passed, 5 skipped.
- **The interrupt-report helper now states its log list.** `create_interrupt_report(user_request="Original", action_logs=None)` builds `action_logs=list(action_logs or [])`, so the pinned case declares its single `SKIPPED` log rather than relying on an implicit empty list, and every other caller keeps the pre-dispatch shape byte-identical. The parameter defaults to `None` and copies rather than sharing a list, because the pinned assertion compares the report by *identity* against `mock_run_plan.execute.return_value`; a mutable default or a fresh report would break it silently.
- **The presence half of the Harness deliverable is deliberately deferred, not skipped.** `tests/harness/setup/mocks.py` already ships `mock_env`, a container-registered auto-specced `ISystemEnvironment` double whose `isatty` a case drives directly, so no new helper is warranted. Threading it into `SessionOrchestrator` before `__init__` accepts the port (Impact 5, `[MIGRATE]`) would register a double the constructor ignores, which is dead code at this commit; adoption therefore lands with Impact 5 and the factory threading of Impact 9.
- **Presence defaults rather than becoming required.** `SessionOrchestrator.__init__` takes the environment as a defaulted parameter, so every existing construction site keeps working; a required argument would migrate tests that have nothing to do with this law, including the shared `_orchestrator` factory.
- **The pinned all-skipped case migrates with the gate, not before it.** Today a `SKIPPED` log still reaches `persist_report`, so the explicit skip shape passes under current behaviour and only the missing keyword was Red. The assertion flips to `clear_execution_marker` in the same commit that introduces the predicate, because splitting them leaves the suite red between commits. Global suite at this commit: 3106 passed, 5 skipped.
- **A presence-less interrupt resolves as a declined quit.** The gate prints the existing interrupt notice and returns `None`, which lands on the same decline arm an empty answer reaches, so the presence branch inherits the predicate instead of restating it.
- **The marker is cleared before the skip arm returns.** Nothing is written, but the marker is still removed, because a surviving `execution.started` outranks the pending plan and would finalize exactly the turn the gate left open.
- **The decline arm resolves on the report's own predicate.** `execute` asks `interrupted_report.has_executed_action` and calls `persist_report` when an action ran with an outcome, `clear_execution_marker` when nothing did. `finalize_turn` is called on neither arm, because transitioning would fabricate a successor turn for a session that is ending.
- **The presence gate sits after the killed-child short-circuit, not before it.** A report carrying any `ActionStatus.INTERRUPTED` log returns unchanged, so the session loop keeps owning that question; only past it does `if pipeline or not self._has_user_presence()` decline by returning `None`, which lands on the same decline arm an empty answer reaches. `pipeline` arrived as a defaulted parameter so both direct-call test sites kept compiling.
- **An absent environment port means presence is unknown, never absent.** `_has_user_presence` answers `True` when no port was injected, so a hand-built orchestrator in a test keeps the interactive path and only the composition root decides the real answer. `container.py`'s `IRunPlanUseCase` factory now resolves `ISystemEnvironment`, which is what makes a redirected or pipeline run terminate with the notice instead of blocking: all seventeen `resolve(IRunPlanUseCase)` call sites, including `session_cli_handlers.py` and `cli_helpers.py`, inherit that answer.
- **The handler's return type was corrected rather than suppressed.** `_handle_interrupted_session` declares `Optional[ExecutionReport]`, and that annotation is what deleted the two bare `# type: ignore` comments on its `return None` paths; a reason comment would have satisfied the bypass policy's letter while leaving the signature dishonest.
- **Core's Red shapes differed by half.** The three skip-arm cases failed on `persist_report` having been called once, the two keep-arm cases and the reply case passed, and all five prompt cases failed with `TypeError` naming the unexpected `system_environment` keyword — five rather than three because they share the `_orchestrator` factory, which made the missing port their single cause.
- **The suite grew by seven, not nine.** 3106 baseline + 4 (the regression file went from 2 to 6 cases) + 3 (the prompt file went from 2 to 5) = 3113 passed, 5 skipped. The 3115 estimate was arithmetic error, not a silently dropped case.
- **`persist_report` needed only its docstring.** It already delegated the marker removal to `clear_execution_marker` and derived the path through `_execution_marker_path`, both landed with the Interface deliverable, so Impact 3's recomposition was already done and what remained was a claim that had gone false: a report is no longer the turn's whole legacy, because a turn that ran nothing keeps its reviewed plan and gains no report.
- **The retired second write was genuinely dead in production.** `ExecutionReportAssembler.assemble` binds `metadata=data.plan.metadata` and `_handle_interrupted_execution` rebuilds the report through `replace(report, run_summary=replace(...))`, so the reference survives and one write reaches both the rendered section and the console echo.
- **The prune retired a parameter, not just a line.** `plan` existed only as that write's target, so it left the signature in the same commit that deleted the write, with all six call sites migrated: the one production call in `execute` and the five direct calls in `test_session_interrupt_prompt.py`. Ruff's selection (`F`, `E`, `W`, `C901`, `PLR`, `TID`) carries no unused-argument rule, so nothing would have flagged it; the downstream audit is what makes a dead parameter a defect rather than a style note.
- **The reply is pinned through the assembled shape, not by a second write.** `test_reply_reaches_the_plan_annotation_through_the_assembled_report` builds a `Plan` carrying a real `ActionData` and a report from the real `ExecutionReportAssembler`, then asserts the reply landed on `plan.metadata`, so the contract the deletion depends on is stated by the production wiring. A pure deletion admits no Red — two writes of one value to one mapping are indistinguishable — and the first draft failed at construction instead, on `Plan.__post_init__`'s own `assert self.actions`, because a plan production could produce has already passed validation and review.
- **A second test depended on the deleted write, and its correction is what made the gate green.** `test_q_cancel_message_terminal_output.py` hand-built an `INTERRUPTED` report whose `metadata` was a separate dict from the plan's, so its console-echo assertion passed only because the handler also wrote the plan's annotation; `build_mocks(plan)` now binds the report to that mapping through `replace(make_interrupt_report(), metadata=plan.metadata)`, which is what the assembler does. The file's `mock.patch` and bare `MagicMock` usage is left for the Verification audit rather than folded into this atomic change.
- **Migration added one case and restored two.** 3114 = 3113 + the aliasing pin, with the corrected q-cancel double returning its two pre-existing cases to green rather than contributing new coverage.
- **Cleanup found a third component page the slice header never listed.** The `Component Docs` header names `SessionOrchestrator` and `ExecutionReport`, but Impact 2 and 3 also migrate `SessionLifecycleManager`, so the As-Built audit read that page too. It documented the marker removal as `persist_report`'s own behaviour and never mentioned `clear_execution_marker`, so the primitive the skip arm depends on was undocumented at its source. The page now carries `marker_clear_is_idempotent` and a `clear_execution_marker` operation, and `marker_cleared_after_report` attributes the removal to the primitive that `persist_report` composes.
- **The gate's three facts landed as three invariants, not one.** `interrupt_presence_gate` answers who may ask, `interrupt_persistence_gate` answers what gets written, and `interrupt_marker_clear_unconditional` answers what is dropped either way. Folding them into the pre-existing `interrupt_persistence` invariant would have recreated exactly the presence-versus-approval conflation the Ubiquitous Language warns about, where one flag reads like presence while meaning approval.
- **The record gate belongs to the caller, not to `persist_report`.** The tempting precondition — "the turn executed at least one action" — is false: an approved plan with every action deselected finalizes normally and writes a report with nothing executed, the slice's own Deselected-run edge case. The page therefore states that `finalize_turn` always persists while the interrupt path persists only on `has_executed_action`, which is where the predicate actually applies.
- **The aliasing fact sits under Data Contracts on the orchestrator page.** The claim is that one mapping is shared between the report and the plan, which is what lets a single write serve both the rendered `## User Request` section and the console echo. Filing it under a method would have made it look like a behaviour of the handler rather than a property of the objects.
- **The port page needed one clause because the marker's life got shorter.** `session_manager.md` declared the constant and said `finalize_turn` removes it once `report.md` is written, which stays true but stopped being the whole story once a gated quit began dropping it with no report at all. A documented lifetime that omits the one path clearing it without a report is how the next reader concludes a leftover marker cannot exist on a pending turn.
- **The milestone debt entry was reconciled, the archived slice was not.** `07-runtime-reliability.md` recorded the ungated interrupt prompt as unowned debt needing its own slice; this is that slice, so the entry now records delivery and links here. `00-57`'s historical notes are left untouched, because a closed slice is a record of what was known then rather than a claim about the code now.
- **Impact 10's six descriptions map onto five test homes, and two of them were already pinned elsewhere.** The resume round-trip is the pre-existing `test_no_message_reexecutes_unchanged` in `test_session_lifecycle_pending_plan_non_communication_resume.py`, which proves a pending turn re-executes the plan it already has. Hand-executed-then-quit is pinned twice at the tier that owns it: `test_interrupted_plan_preserves_manually_executed_logs` proves the interrupted report carries the hand-run action's real status, and the `success`/`failure` arms of `test_declined_quit_that_executed_an_action_keeps_the_report` prove the gate then keeps that report. Unattended-drain parity needs no case of its own, because a drain interrupted before dispatch leaves no `INTERRUPTED` log and therefore reaches the identical `elif is_session and plan_path` arm the `nothing-dispatched` and `all-skipped` parametrizations already drive; a drain-labelled duplicate would assert one execution path twice.
- **The two genuinely missing cases were A2 and B2, and both are characterization tests rather than Red-driven ones.** Annotation-then-decline and annotation-then-reply already held; they held *unpinned*, so a future refactor could persist the draft "for safety" or render it beside the reply with nothing objecting. `test_annotation_then_decline_writes_nothing` asserts `persist_report`, `finalize_turn`, and `write_file` are all untouched, and `test_annotation_then_reply_supersedes_the_annotation` asserts the reply is the single value on the one shared mapping. Passing on first run is the finding, not a skipped Red step.
- **B2 could only be written against the real assembler.** The mocked `run_plan.execute` hands back a report whose metadata is its own dict, so a reply assertion against that double would pass for the wrong reason; the case therefore assembles the report through `ExecutionReportAssembler` and pins the aliasing with `result.metadata is plan.metadata`. The first draft died at construction instead, on `Plan.__post_init__`'s own `assert self.actions`.
- **The notice claim was misattributed, not invented.** `handle_interrupt` (`cli_helpers.py:67-69`) prints `format_interrupt_notice(guard.source)` and returns when `pipeline or not system_env.isatty()`; `_handle_interrupted_session` is a bare `return None` with no output; the decline arm prints `format_termination_notice("Session terminated.")`. Both the law and `interrupt_presence_gate` now name the real printer of each text, because a law that assigns a print to a component performing none invites a future reader to add it and duplicate the output.
- **The follow-up deliverable was appended rather than folded in.** The slice's own Verification phase opened the gap, and closing a slice with a false sentence in the law plus two documented product decisions unpinned would have made its checkboxes the only evidence of completeness. Global suite after this deliverable: 3116 passed, 5 skipped.

## Verification
1. **Quit before anything runs:**
   Run `teddy start`, let the plan appear, press `q` without opening the message editor, and decline the continuation prompt.
   Verify the turn directory contains `plan.md`, no `report.md`, and no `execution.started` marker.
2. **Resume re-presents the plan:**
   Run `teddy resume`.
   Verify the reviewer opens the same plan again and that no successor turn directory was created before execution.
3. **Quit after something ran:**
   Run `teddy start`, approve the plan so at least one action executes, press `q`, and decline.
   Verify `report.md` exists and records the executed and skipped actions.
4. **Annotation then decline:**
   Run `teddy start`, press `m` at the plan, type an instruction, press `q`, and decline.
   Verify no `report.md` is written and that `teddy resume` re-offers the plan without the discarded annotation in the message editor.
5. **Reply after nothing ran:**
   Run `teddy start`, press `q` at the plan before any action executes, and answer the prompt with any text.
   Verify `report.md` exists despite no action having run, that its single user request carries that reply, that a successor turn was created, and that the reply is still echoed to the console, since that echo reads the plan's annotation the aliased write populates.
6. **Manual execution then quit:**
   Run `teddy start`, let the plan appear, highlight an action and press `x` to run it, then press `q` and decline the continuation prompt.
   Verify `report.md` exists although the batch never started, that the hand-run action appears with its real status while the rest are recorded as skipped, and that `teddy resume` continues from a completed turn instead of re-offering the plan.
7. **Instruction already supplied at start:**
   Run `teddy start -m "summarise the README"`, press `q` at the plan and answer nothing.
   Verify the continuation prompt still appears and that an empty answer terminates with the resume hint.
8. **Unattended drain before anything runs:**
   Run `teddy start -y`, interrupt with `Ctrl+C` before the first action dispatches, and answer nothing.
   Verify the turn keeps `plan.md`, gains no `report.md`, holds no `execution.started` marker, that no successor turn directory was created, and that `teddy resume` re-presents the plan.
9. **No terminal attached:**
   Run `teddy start < /dev/null` and interrupt before dispatch.
   Verify the interrupt notice is printed instead of a question, that the process exits without waiting for input, and that the turn is left pending.
