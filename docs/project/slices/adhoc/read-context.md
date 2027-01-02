# Slice: FIFO Read Context, Message-Turn Pruning Guard, and Read Contents Rename
- **Status:** Planned
- **Milestone:** None (ad-hoc)
- **Depends On:** None
- **Specs:** [Context Payload Format](/docs/project/specs/context-payload-format.md), [Interactive Session Workflow](/docs/project/specs/interactive-session-workflow.md), [TeDDy Directory Structure](/docs/project/specs/teddy-directory-structure.md), [Plan Format](/docs/project/specs/plan-format.md), [Plan Validation](/docs/project/specs/plan-format-validation.md), [Report Format](/docs/project/specs/report-format.md), [Manual CLI Workflow](/docs/project/specs/manual-cli-workflow.md)
- **Prototype:** None
- **Component Docs:** [Session Pruning Service](/docs/architecture/core/services/session_pruning_service.md), [Session Service](/docs/architecture/core/services/session_service.md), [Context Service](/docs/architecture/core/services/context_service.md), [Session Orchestrator](/docs/architecture/core/services/session_orchestrator.md), [Session CLI Handlers](/docs/architecture/adapters/inbound/session_cli_handlers.md), [Textual Plan Reviewer](/docs/architecture/adapters/inbound/textual_plan_reviewer.md)
- **Scope Slug:** `read-context`

## Goal
Disable auto-pruning on communication turns, prune the read working set in FIFO (oldest-first) order over an insertion-ordered `read.context`, rename the working-set manifest and its `Resource Contents` section to `read.context` and `Read Contents` across the payload, the report, and the TUI, and raise the read-context token budget default to 50,000.

## Context
- **Pruning is unconditional today.** `SessionOrchestrator.execute` step 2 calls `SessionPruningService.prune(project_context, current_status=…)` whenever `is_session`, a context is present, and a pruning service exists — before `_validate_plan_with_context` and before execution. The TUI reviewer is bypassed on communication turns (`ExecutionOrchestrator._perform_interactive_review` returns the plan unchanged when `plan.is_communication_turn()`), so a `## Message` turn loses working-set files the user never saw and could not prevent.
- **The budget drops largest-first.** `SessionPruningService._apply_global_budget` sorts working-set candidates by `token_count` descending and drops until the sum fits `auto_pruning.resources_context_threshold`. History-scope records are budget-immune.
- **Order is collapsed to alphabetical everywhere.** `context_paths.render_context_entries` sorts positives; `context_paths.resolve_context_entries` returns `sorted(...)`; `SessionRepository.read_context_file` returns a `Set[str]`; `SessionRepository.resolve_context_paths` wraps each scope in `sorted(...)`. So `resources.context` on disk is alphabetical, and "prune at the top" today would mean alphabetically first, not oldest-added. FIFO requires insertion order to survive write → read → expand → collect → prune → write-back.
- **The section rename has two surfaces.** The payload renders `## Resource Contents` from `ContextService` (`PayloadSection.RESOURCE_CONTENTS = "Resource Contents"`). The report renders `## Resource Contents` from `execution_report.md.j2` in non-session mode. Both become `## Read Contents`.
- **The only hint today is the report note.** `- **Note:** Up-to-date contents are provided under \`Resource Contents\`.` renders under a successful non-line-scoped `READ` (`log in report_ns.resource_logs`). The report carries no destination-scope info, so making it name `Session Resources` when the target is already covered by `session.context` requires scope to reach the formatter. There is no per-resource hint in `input.md` today.
- **Config and detection.** `AutoPruningConfig.resources_context_threshold` defaults to `8000` in `config_schema.py` and the bundled `resources/config/config.yaml`. No legacy-alias mechanism exists in `config_schema`/`yaml_config_adapter`, so a renamed key falls back to the new default. `session_cli_handlers.detect_session_context` gates the session on `resources.context` existing; the rename moves that gate.
- **Measured budget inputs** (cl100k_base, this session): `session.context` seed ≈ 7,175 tok (`PROJECT.md` 2,433 + `ARCHITECTURE.md` 4,687 + wrapper); retained history averages ~5.88 pairs (ceiling 7, batch 5), per-pair 0.9k–14.6k tok; overhead ≈ 900 tok; non-read baseline ≈ 20k typical, up to ~48k report-heavy. Headroom under a 125k window is ~77k worst case, ~105k typical — 50,000 fits with margin.
- **Internal scope label.** `Resources` is the scope key in `ContextService._SCOPE_RANK` / `_WORKING_SET_SCOPES`, in the maps returned by `detect_session_context` and `resolve_context_paths`, and in the TUI `RESOURCES_LABEL` sentinel plus the `Resources:` / `• Resources` labels.

## Scenarios

> As a session user, I want a message turn to leave my working set untouched so an agent's question or handoff does not silently drop files I never got to review.

```gherkin
Given a session with files in the read working set
When the agent answers with a `## Message` plan
Then the next turn's read.context still lists every file that was in the working set
And no validation-failure, retention, or budget deselection occurred
```

> As a session user, I want the working set pruned oldest-first so the most recently read files survive the budget.

```gherkin
Given read.context lists files in the order they were read
And their total exceeds auto_pruning.read_context_threshold
When an action-plan turn prunes the working set
Then the oldest entries are dropped first
And the most recently read entries survive
And a re-read path moves to the end of read.context
```

> As a user reading input.md and a teddy execute report, I want the working-set section named Read Contents and the manifest named read.context so the names describe what they hold.

```gherkin
Given a session turn has pulled files into the working set
When the next input.md is assembled
Then the section heading reads `## Read Contents`
And the manifest on disk is `read.context`
When a stateless execute report embeds a successful READ
Then it renders `## Read Contents`
And the READ note names `Read Contents`
```

## Edge Cases
- **Message turn skips all pruning:** If the plan is a communication turn (`plan.is_communication_turn()`), then `SessionOrchestrator.execute` does not call `prune()`, so validation-failure, retention, and budget pruning all skip, because the user never gets the TUI on a message turn and cannot deselect a file to prevent its pruning.
- **Action turn still prunes, now FIFO:** If the plan carries an `## Action Plan`, then pruning runs and the budget drops `read.context` candidates oldest-first (lowest manifest position) until the total fits the read-context threshold.
- **Re-add refreshes recency:** If a `READ`/`CREATE`/`EDIT` targets a path already listed in `read.context`, then the path moves to the end (most recent), so re-reading a file protects it from FIFO pruning.
- **Session and history order untouched:** If `session.context` or `history.context` are read, then they render alphabetical/chronological as today, because only the read working set becomes insertion-ordered and reordering session resources would forfeit the byte-stable cached prefix.
- **Order survives the whole pipeline:** If a file is added to `read.context`, then its insertion position is preserved through write → read → expand → collect → prune → write-back, because FIFO reads that order and any sort on the read path would make "top" mean alphabetical-first.
- **Single over-budget file:** If dropping every older candidate still leaves the newest file above the threshold, then that last file is dropped too, because the budget is a hard ceiling (matching the current largest-first loop's end state).
- **Renamed key ignores the old name:** If a user's `.teddy/config.yaml` still sets `auto_pruning.resources_context_threshold`, then it is ignored and `auto_pruning.read_context_threshold` falls back to 50,000, because the rename is a hard break with no legacy alias.
- **Old on-disk session stops detecting:** If a session directory carries `resources.context` but not `read.context`, then `detect_session_context` returns `None` and the session is not recognized, because the filename rename is a hard break for pre-1.0 dev artifacts.
- **Hint target in Session Resources:** If a successful `READ`'s target is already covered by `session.context` (so it renders under `## Session Resources`), then the report note names `Session Resources` rather than `Read Contents`, because the note points at where the fresh content actually lands.
- **TUI label set:** The reviewer shows a `Read:` root and a `• Read` breakdown row in place of `Resources:` / `• Resources`, and `e` on the Read root opens `read.context`.

## Key Unknowns

- [ ] [Technical] Order-preserving manifest pipeline for the read scope: making insertion order survive write → disk → read → expand → collect → prune → write-back requires converting the `Set`-typed working-set paths into ordered containers and relaxing the alphabetical sort in `render_context_entries`, `resolve_context_entries`, and `resolve_context_paths` for the read scope only, while `session.context` and `history.context` keep sorted order (byte-stable cached prefix). Design Sensitivity: if the read-scope order can be preserved behind a scoped flag with session/history byte-identical → bounded refactor; if the set-based write site cannot cheaply preserve order → the write path needs an ordered container and a read-manifest renderer variant, widening the change.
- [ ] [Technical] Report-hint scope source: to name `Session Resources` when a READ target is already covered by `session.context`, the report must know the target's destination scope, which the action log does not carry today. Design Sensitivity: if scope can ride the log params or a report-time roster lookup → the hint is cheaply scope-aware; if not → the note stays generic or the threading widens the formatter boundary.
- [ ] [Functional] TUI labels and note wording: the reviewer labels (`Read:` root, `• Read` row, `RESOURCES_LABEL` sentinel, preview strings `read.context` / `Read manifest`) and the exact report note copy. Design Sensitivity: a looks-like prototype pins the label set and note text; if the sentinel renames, the section-walk and index-slice tests migrate with it.

## Impact
1. `[EXTEND]` `SessionPruningService._apply_global_budget` — change the budget victim order from token-descending to the working set's manifest (FIFO) order, dropping the oldest `read.context` entry first; largest-first goes away.
2. `[MIGRATE]` `SessionOrchestrator.execute` (step 2 pruning call) — skip pruning when `plan.is_communication_turn()`.
3. `[MIGRATE]` read-scope manifest ordering — `core/utils/context_paths.py` (`render_context_entries`, `resolve_context_entries`), `core/services/session_repository.py` (`read_context_file`, `resolve_context_paths`), `core/services/context_service.py` (`_resolve_scoped_paths`, `_partition_paths`, `_collect_items`) preserve insertion order for `read.context` while leaving session/history alphabetical, and `SessionService.transition_to_next_turn` holds the working set in an ordered container so harvest and write-back keep FIFO and re-adds move to the tail.
4. `[MIGRATE]` rename `resources.context` → `read.context` — `session_cli_handlers.detect_session_context`, `SessionRepository` manifest paths, `SessionService` create/bootstrap/transition writes, and `textual_plan_reviewer_previews` (`resources.context` → `read.context`, `Resources manifest` → `Read manifest`, unavailable message).
5. `[MIGRATE]` rename the `Resource Contents` section → `Read Contents` — `ContextService` `PayloadSection` and `CONTENT_SECTION_ORDER`, the report template `execution_report.md.j2` (`## Resource Contents` heading and the READ note), and the `report_parser` observer.
6. `[MIGRATE]` rename config `auto_pruning.resources_context_threshold` → `auto_pruning.read_context_threshold` and default `8000` → `50000` — `config_schema` (`AutoPruningConfig`, `_FieldSpec`), `session_pruning_service` (rename reader + read the new key), bundled `resources/config/config.yaml`.
7. `[MIGRATE]` internal scope label `Resources` → `Read` and TUI labels — `ContextService` scope rank/working-set set, the scope maps from `detect_session_context` / `resolve_context_paths`, `textual_plan_reviewer_logic` sentinel, `_helpers` group + breakdown row, `_previews`.
8. `[MIGRATE]` specs and component docs — update the seven specs in **Specs** and the six component docs for the rename, the FIFO ordering invariant, the message-turn guard, and the config key/default; also refresh `## Resource Contents` in [07-07](/docs/project/slices/07-07-report-rendering-consolidation.md) and Milestone 07 requirement 10.

## Deliverables
- [ ] **Interface** - Establish the order-preserving read-manifest contract: a scoped read returning insertion-ordered entries while session/history keep their sorted order, with the surface (flag or dedicated reader) that signal it; add no new public port names unless the prototype proves one is required.
- [ ] **Harness** - Extend the reviewer context scenarios with the `Read` scope label and add an in-memory manifest double recording insertion order so FIFO pruning and re-add-moves-to-tail are observable.
- [ ] **Core** - Guard the `SessionOrchestrator.execute` pruning call with `not plan.is_communication_turn()`.
- [ ] **Core** - Convert `SessionPruningService._apply_global_budget` to drop working-set candidates in manifest (FIFO) order, oldest first, keeping history budget-immune.
- [ ] **Core** - Make the read working set insertion-ordered end to end: ordered read of `read.context`, insertion-ordered resolution/expansion for the read scope, ordered harvest re-add (move to tail), and FIFO-preserving write-back.
- [ ] **Adapter** - Update `SessionRepository`, `SessionService`, and `ContextService` read/write paths, the `execution_report.md.j2` template and note, and the `report_parser` observer for the `read.context` / `Read Contents` rename.
- [ ] **Adapter** - Rename the config key and raise the default (`config_schema`, bundled `config.yaml`) and read the new key in `SessionPruningService`.
- [ ] **Migration** - Rename the manifest, section, scope label, config key, and TUI labels across `src`, and migrate the ~20 test files each that pin `resources.context` and `Resource Contents` to the new names and FIFO order.
- [ ] **Migration** - Update the seven specs and six component docs for the new contracts, and refresh the `## Resource Contents` references in [07-07](/docs/project/slices/07-07-report-rendering-consolidation.md) and Milestone 07 requirement 10.
- [ ] **Cleanup** - Remove the old `resources.context`, `Resource Contents`, and `resources_context_threshold` literals and any shims once every caller has migrated.

## Implementation Notes
- The hint is interpreted as: rename the report note's section name to `Read Contents` and make it scope-aware so it names `Session Resources` when the target is already covered by `session.context`. No new payload-side hint is added in `input.md` beyond the section rename and the existing scope partition. Confirm this reading before implementation.

## Verification
1. **Message-turn prune guard:**
   Start a session and run a `## Message` turn.
   Confirm the next turn's `read.context` still lists every file that was in the working set before the message turn.
2. **FIFO budget:**
   Set `auto_pruning.read_context_threshold` low and `READ` several files in a known order.
   Confirm the oldest-added entries are dropped first and the most recent survive.
3. **Rename surfaces:**
   Open the next turn's `input.md` and confirm the heading reads `## Read Contents` and the manifest on disk is `read.context`.
   Run a stateless `teddy execute` with a successful `READ` and confirm the report shows `## Read Contents` and the note names `Read Contents`.
4. **TUI:**
   Open the plan reviewer and confirm the Context tree shows `Read:` and the breakdown row `• Read`, and that `e` on the Read root opens `read.context`.
5. **Budget default:**
   Inspect `auto_pruning.read_context_threshold` with no user override and confirm it defaults to 50,000.
