# Slice: Allow Missing for READ, MOVE, and DELETE
- **Status:** Completed
- **Milestone:** None (ad-hoc)
- **Depends On:** None
- **Specs:** [Plan Format](/docs/project/specs/plan-format.md), [Plan Validation](/docs/project/specs/plan-format-validation.md)
- **Prototype:** None
- **Component Docs:** [PlanValidator](/docs/architecture/core/services/plan_validator.md), [ExecutionOrchestrator](/docs/architecture/core/services/execution_orchestrator.md), [ActionDispatcher](/docs/architecture/core/services/action_dispatcher.md)
- **Scope Slug:** `allow-missing`

## Goal

Give a plan a way to say that an absent target is an expected outcome rather than a defect. A READ probing whether a repository uses a `justfile` or a `Makefile`, a DELETE cleaning a directory that may already be clean, and a MOVE of an artifact that may never have been produced all share one shape: the absence is informative. Today each of them fails validation before a single action runs, so a plan cannot express the question at all.

## Context

- `IPlanValidator.validate(plan)` runs over the whole parsed plan before dispatch, at `execution_orchestrator.py:389` and `session_orchestrator.py:673`, so a missing target is rejected before the action that would have created it can run.
- The existence rules live in dedicated validators: `ReadActionValidator` returns `File to read does not exist`, `MoveActionValidator` requires the source, `DeleteActionValidator` requires the target, and `EditActionValidator` returns `File to edit does not exist`. `plan-format-validation.md` documents all four, at lines 58, 86, 92, and 99.
- `ActionStatus.SKIPPED` is already produced at execution time by `action_executor.py:80` through `_create_intercepted_log`, and `execution_report_assembler.py:66` maps an all-skipped plan to `RunStatus.SKIPPED`, so the outcome needs no new status type.
- `EXECUTE` already carries `Allow Failure` as the naming precedent for an optional parameter that permits an expected non-success, so this parameter is its structural analogue rather than a new vocabulary.
- The report renders any new parameter for free, because `execution_report.md.j2` loops `params.items()` under its generic parameter block.
- The READ handlers resolve their bytes inside `execute` rather than at parse time, so a file written by an earlier EXECUTE in the same plan is present when the READ finally runs. That is what makes a capture-then-read plan validatable, and it is why this parameter composes with the vision slice's MRP rule.
- Both this slice and [image-inspection](/docs/project/slices/adhoc/image-inspection.md) amend `MRP.md`, because that slice's vision rule names this parameter. The engineering work is independent, but the two would collide on that single file, so either dispatch them in sequence or let the second merge the other's MRP edits.

## Scenarios

> As an agent, I want to probe for an optional file so that I can adapt to whichever convention a project actually uses.

```gherkin
Given a project may use a justfile or a Makefile
When I read one path with Allow Missing set and it is absent
Then that action reports SKIPPED with the missing path as its reason
And the remaining actions run normally
```

> As an agent, I want to capture a screenshot and inspect it inside one plan so that I do not spend a whole turn discovering that the capture produced nothing.

```gherkin
Given a capture action writes artifacts/shot.png
When the following READ declares Allow Missing and the capture failed
Then the READ reports SKIPPED rather than failing validation beforehand
And the report names why the file was absent
```

## Edge Cases

- **Skipped READ and context growth**: If a READ skips, then its target must not be added to the next turn's context, because the auto-add rule is conditioned on a successful read and a skipped one inspected nothing.
- **MOVE destination exists**: If a MOVE destination already exists, then validation still fails, because that guard is deliberate and the action carries no overwrite escape hatch.
- **DELETE on a non-empty directory**: If a directory still holds entries and `Recursive` is absent, then validation still fails, because tolerance is about absence rather than about scope.
- **Missing required parameter**: If the path parameter itself is absent or empty, then validation still fails, because that is a malformed action rather than an absent target.
- **URL target**: If a READ of a URL returns not-found, then it stays a fetch failure recorded in the web content cache rather than a missing-path skip, because a remote 404 is a different fact from an absent local file.
- **EDIT deliberately excluded**: If a file to edit is absent, then validation still fails, because an edit of a nonexistent file is a mistaken CREATE and silently skipping it would hide the real mistake.
- **FIND block not matched**: If an EDIT's file exists but its FIND block does not match, then the failure stays hard, because that is a different condition from a missing file and silently skipping it would hide a wrong edit.
- **Boolean spelling**: If the parameter is written `TRUE`, then it reads as true, because the parser accepts any capitalisation of `true` and treats every other value as false.
- **All actions skipped**: If every action in the plan skips, then the run resolves to `RunStatus.SKIPPED` rather than success, because a plan that observed nothing must not look like one that did.

## Key Unknowns

- None. Every rule this parameter relaxes is already documented in `plan-format-validation.md`, the `SKIPPED` outcome already exists at execution time, the report renders new parameters without code, and the boundaries above follow from decisions already taken. The Developer therefore receives no open `[Domain]`, `[Technical]`, `[Functional]`, or `[Harness]` question.

## Impact

1. `[EXTEND]` `plan-format.md` — an `Allow Missing` bullet on READ, MOVE, and DELETE, modelled on the `Allow Failure` bullet `EXECUTE` already carries.
2. `[MIGRATE]` `plan-format-validation.md` — each of the three existence rules states how the parameter changes it, so the documented contract matches the implemented one.
3. `[MIGRATE]` `ReadActionValidator`, `MoveActionValidator`, `DeleteActionValidator` — accept the parameter and stop reporting absence when it is set, while every other check they perform stays untouched.
4. `[MIGRATE]` The READ, MOVE, and DELETE handlers — map an absent target to a `SKIPPED` log carrying the missing path as its reason, and leave the target out of the next turn's context.
5. `[MIGRATE]` `MRP.md` — the `Allow Missing` bullet on the three action sections, and the clause on the vision rule that names it where an artifact may not exist yet.

## Deliverables

- [x] **Migration** - Inject `IFileSystemManager` into `ActionDispatcher` and update every direct construction site (the container registration plus the four test sites across three files), so the execution seam can test for absence without a behavioural change.
- [x] **Core** - Parse `Allow Missing` on READ, MOVE, and DELETE and coerce it to a boolean through the shared `coerce_action_params` helper.
- [x] **Core** - Make `ReadActionValidator`, `MoveActionValidator`, and `DeleteActionValidator` treat an absent target as acceptable when `Allow Missing` is set, while leaving every other guard (directory, destination-exists, non-empty directory, path safety) hard.
- [x] **Core** - Make `ActionDispatcher` map an absent target to a `SKIPPED` log carrying the missing path as its reason, pop `Allow Missing` before dispatch so it never reaches an adapter, and leave a URL READ to its fetch-failure path.
- [x] **Core** - Pin, with a regression test, that a skipped READ's target is excluded from the next turn's context.
- [x] **Migration** - Amend `plan-format.md`, `plan-format-validation.md`, and `MRP.md` so the documented contract states the parameter beside the rule it relaxes.

## Implementation Notes

### Findings that shaped the plan

- The three existence guards live in `validation_rules/filesystem.py`: `ReadActionValidator` (`File to read does not exist`), `MoveActionValidator` (`Source path does not exist`), and `DeleteActionValidator` (`Path to delete does not exist`). Each validator already receives `IFileSystemManager`, so honouring `Allow Missing` needs no new port.
- `Allow Missing` must be parsed in three strategies: `parse_resource_action` (serves READ), `parse_move_action`, and `parse_delete_action`. Coercion reuses `coerce_action_params(..., {"allow_missing": bool})`, whose `_coerce_bool` accepts any capitalisation of `true` (satisfying the boolean-spelling edge case), instead of adding a fourth hand-rolled coercer.
- The `SKIPPED` outcome already exists (`ActionExecutor._handle_skipped_action` → `_create_intercepted_log`) and the report assembler already maps an all-skipped plan to `RunStatus.SKIPPED`; the report template renders an unknown parameter generically, so no template change is required.
- A skipped READ is already excluded from the next turn's context because `session_service._apply_single_log_effect` returns early on `ActionStatus.SKIPPED`/`PENDING`; the context deliverable therefore needs a regression test, not production code.
- `action_changeset_builder.create_change_set` returns `None` for READ/MOVE/DELETE, so the batch path's pre-dispatch change-set build cannot read a missing target and cannot pre-empt the skip.

### Seam decision

An absent target is tolerated only at execution, but the two execution surfaces differ: the batch path runs through `ActionExecutor.confirm_and_dispatch`, while the TUI hand-execute path calls `ActionDispatcher.dispatch_and_execute` directly. The only common seam is `ActionDispatcher.dispatch_and_execute`, so the absence check and its `SKIPPED` mapping live there. Because that seam needs `path_exists`, `ActionDispatcher.__init__` gains an `IFileSystemManager` dependency. That constructor is a shared seam (the container registration plus four test sites across three files), so the plan opens with a dedicated Migration deliverable that injects the dependency and updates every site without changing behaviour. `Allow Missing` is popped before dispatch so it never reaches an adapter, and a URL READ bypasses the check and keeps its fetch-failure path.

### Deliverable ordering

No new Interface or Wiring deliverable exists: the capability reuses `IFileSystemManager.path_exists`, the existing parser and dispatcher seams, and the existing `SKIPPED` status. The prerequisite seam migration therefore opens the plan, followed by parse, validators, dispatcher, the context regression test, and the spec migration.

### Deliverable 1 — Migration notes

- `ActionDispatcher.__init__` now takes `file_system_manager: IFileSystemManager`, injected but not yet consulted (the absence check lands in the dispatcher deliverable). The container registration auto-wires it because `IFileSystemManager` is already registered, so only the four direct-construction test sites needed edits: `test_action_dispatcher_move_delete.py` (both tests, reusing the existing `mock_fs` fixture), `test_pipeline_message_break.py` (reusing its local `Mock(spec=IFileSystemManager)`), and `test_action_dispatcher_interrupted_status.py` (gaining a hand-rolled `_StubFileSystem`).

### Deliverable 2 — Parse notes

- `parse_resource_action` (serves READ), `parse_move_action`, and `parse_delete_action` now map the `Allow Missing` metadata key to `allow_missing` through each strategy's `text_key_map`, then coerce it with the shared `coerce_action_params(..., {"allow_missing": bool})`. `_coerce_bool` treats any capitalisation of `true` as true, satisfying the boolean-spelling edge case without adding a fourth hand-rolled coercer.
- The harness `MarkdownPlanBuilder.add_read`/`add_move`/`add_delete` gained an optional `allow_missing` flagged through a shared `_render_flag` helper, so a caller-supplied string (e.g. `TRUE`) reaches the parser verbatim for the capitalisation test.

### Deliverable 3 — Validator notes

- `ReadActionValidator` returns the missing-file error only when `allow_missing` is unset; a tolerated absence falls through to `read_errors`. The directory guard moved to an `elif` branch so it only fires when the path exists.
- `MoveActionValidator` tolerates an absent source under `allow_missing` but still runs the destination-exists check unconditionally, so a rename onto an existing target keeps failing.
- `DeleteActionValidator` returns `[]` for a tolerated absence (there is no directory to inspect), while the non-empty-directory guard still runs whenever the path exists.
- The required-parameter checks (MOVE `Source`, DELETE `Path`) are untouched, so a malformed action fails regardless of `allow_missing`.
- New coverage lives in `tests/suites/unit/core/services/test_validator_allow_missing.py`; it constructs each validator directly with the shared `mock_fs` fixture and covers only the tolerance plus the guards that must stay hard while the flag is set, leaving the strict-default failures to their existing files.

### Deliverable 4 — Dispatcher skip notes

- `ActionDispatcher.dispatch_and_execute` now consults `_tolerated_absent_target` before building execution params: when an `allow_missing` action's target is a local path that does not exist, it returns a `SKIPPED` `ActionLog` whose `details` names the missing path (`Target does not exist: <path>`) and the adapter is never reached.
- A URL READ is exempted from the check and keeps its fetch-failure path; a required target (no flag) still dispatches, so the flag alone gates the skip.
- `_prepare_execution_params` pops `allow_missing` so it never leaks into an adapter call; the log params still carry it for the report, where the generic parameter render loop shows it.
- Coverage lives in `tests/suites/unit/core/services/test_action_dispatcher_allow_missing.py`, using a recording factory stub (asserting `create_action` is never called for a skip) and the shared `mock_fs` fixture for existence.

### Deliverable 5 — Context regression pin notes

- No production change: the exclusion already exists because `_apply_single_log_effect` returns early on `ActionStatus.SKIPPED`/`PENDING`. Discovery also found `test_transition_to_next_turn_prevents_context_leakage_on_failure` already pins plain SKIPPED exclusion at the `transition_to_next_turn` seam.
- The new pin lives in `tests/suites/unit/core/services/test_session_service.py` beside that sibling and carries the real Allow Missing log shape (`params={"resource": ..., "allow_missing": True}`). It adds the invariant the existing test does not cover: an Allow Missing READ that genuinely succeeded still enters the next turn's context, so the flag tolerates absence without suppressing a real read.
- It is a deliberate regression pin (green on first write) per the slice's note that this deliverable needs a test, not code; its discriminating power is the SUCCESS control, which fails if the SKIPPED early-return is removed or the flag is made to suppress a genuine read.

### Deliverable 6 — Documentation notes

- `plan-format.md` gained an `Allow Missing` bullet on READ and an `Allow Missing` parameter on MOVE and DELETE, each modelled on EXECUTE's `Allow Failure` precedent and each naming the guard that stays hard.
- `plan-format-validation.md` restates the READ local-file, MOVE source, and DELETE target rules as "must exist (unless Allow Missing is true)", naming the `SKIPPED` outcome and the surviving guard.
- `MRP.md` carries an optional `Allow Missing` bullet on the READ, MOVE, and DELETE action blocks. The Impact's "vision rule" clause is deferred: the rule belongs to the not-yet-implemented `image-inspection` slice, and a grep confirmed MRP carries no vision or image rule today, so referencing it here would be a dangling instruction.
- As-Built: `action_dispatcher.md` now records the `IFileSystemManager` dependency, the two-argument constructor, the `tolerated_absence` invariant, the `allow_missing` strip in `parameter_normalization`, and the `SKIPPED` short-circuit in `dispatch_and_execute`. `plan_validator.md` records that READ, MOVE, and DELETE tolerate an absent target under `Allow Missing` while every other guard stays hard.

## Verification

1. **Tolerated absence:**
   Run a plan containing a READ of `does-not-exist.txt` with `Allow Missing: true`.
   Confirm validation passes, the action reports SKIPPED, and the report names the missing path as the reason.
2. **No silent success:**
   Run the same plan without the parameter.
   Confirm validation fails with `File to read does not exist` before any action runs.
3. **Preserved guards:**
   Run a MOVE whose destination already exists, with `Allow Missing: true`.
   Confirm validation still fails, because only the source tolerates absence.
4. **Context growth:**
   Inspect the following turn's payload after a skipped READ.
   Confirm the skipped path is absent from its resource sections.

## Completion

- All six deliverables implemented and committed: `7b2c8c27`, `195076a9`, `fe996068`, `9b71f16b`, `f6b06ed3`, `4c7f07b1`.
- Quality Audit passed: no skeleton/mock/stub markers in the touched core files, `allow_missing` surfaces confined to the dispatcher, the three parser strategies, and the three filesystem validators, every `ActionDispatcher(` site passes `file_system_manager`, and both validation entry points reach the tolerance through the shared `PlanValidator`.
- Full suite: 3227 passed, 5 skipped.
- Out-of-scope debt — `parse_execute_action` still hand-rolls boolean coercion for `Allow Failure` and `Background` with `value.lower() == "true"` instead of the shared `coerce_action_params` / `_coerce_bool` helper; `Overwrite`, `Allow Missing`, and `Recursive` already route through that helper. Scheduled as Requirement 16 of the Cross-Cutting Consolidation milestone rather than in this ad-hoc slice.
