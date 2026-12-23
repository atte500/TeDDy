# Slice: Split Turn Context into History and Resources
- **Status:** In Progress
- **Milestone:** None (ad-hoc)
- **Depends On:** None
- **Specs:** [Teddy Directory Structure](/docs/project/specs/teddy-directory-structure.md), [Context Payload Format](/docs/project/specs/context-payload-format.md)
- **Prototype:** None
- **Component Docs:** [Session Service](/docs/architecture/core/services/session_service.md), [Session Pruning Service](/docs/architecture/core/services/session_pruning_service.md), [Context Service](/docs/architecture/core/services/context_service.md), [Session CLI Handlers](/docs/architecture/adapters/inbound/session_cli_handlers.md), [Textual Plan Reviewer](/docs/architecture/adapters/inbound/textual_plan_reviewer.md), [Config Service](/docs/architecture/core/ports/outbound/config_service.md), [Session Manager](/docs/architecture/core/ports/outbound/session_manager.md)
- **Scope Slug:** `manifest-split`

## Goal
Split the per-turn context manifest into `history.context` (this session's turn records) and `resources.context` (the current turn's working set) so the token budget bounds only the working set while history is bounded only by turn retention, and ship the empirically derived defaults for the three settings.

## Context
- `SessionRepository.resolve_context_paths` reads `session.context` and `turn.context` into `{"Session": [...], "Turn": [...]}` (`session_repository.py:204-216`); `detect_session_context` gates on `turn.context` + `../session.context` + `meta.yaml` and returns the same two-scope map.
- `SessionPruningService` filters only `scope == "Turn"`: `_process_context_item` (line 72), `_collect_turn_metadata` (141), `_map_turn_ids` (315), `_iter_budget_candidates` (389). `_apply_retention_limit` counts distinct numeric turn ids; `_apply_global_budget` drops copies largest-first via `_rank_budget_candidates` / `_record_turn_id`, then whole record sets oldest-first.
- The old cap was effectively a record budget: records averaged ~48.5k tokens against ~5.9k for copies, and records alone exceeded 50k on 84 of 171 turns. A replay validated against the session manifests (exact copy-set 149/173, exact record-id set 162/173, baseline skipped reads 5 vs 2 observed) gives: retention-only history 195 skipped reads but a 191,625-token mean payload (rejected); the split ladder at an 8,000 resource cap with retention ceilings 6/7/8/10 gives projected means 116,085 / 126,292 / 135,224 / 153,197; the resource grid at 6k..12k gives skipped reads 57/68/74/74/75/77/78, an elbow at 8,000 (8k→9k gains 0, 8k→10k gains 1).
- Approved defaults: `resources_context_threshold: 8000`, `max_history_retention: 7`, `retention_batch: 5`. Effective retained depth after a drop is `max(1, 7 - 5 + 1) = 3`, oscillating 3..7 and averaging 5.88 pairs.
- Ordering invariant, confirmed from code and measurement: `transition_to_next_turn` applies pruning before harvest (`session_service.py:322-323`), `input.md` is written from the exact request payload (`planning_service.py:468`), the single `.prune(` caller is `session_orchestrator.py:362`, and across the session 279 of 279 successful READ paths rendered in the next turn's `input.md` while 170 were gone by the second-next manifest. The cap governs the carried set, so the served working set sits above the threshold (~10.4k at 8,000).
- Config plumbing: `AutoPruningConfig` fields and `_FieldSpec` entries in `config_schema.py`; bundled `resources/config/config.yaml:58-64`. `_log_unknown_keys` ignores undeclared sub-keys, so the old setting names silently fall back to the new defaults (breaking change, no legacy read path).
- Other scope seams: `ContextService._collect_items` dedupe (`can_upgrade` from `Turn`), `_partition_paths`; `validation_rules.helpers.is_path_in_context` enumerates `["Session", "Turn"]`; `session_orchestrator._validate_plan_with_context` builds `{"Session": [], "Turn": [selected items]}`; the TUI groups scopes `[("Session", SESSION_LABEL), ("Turn", TURN_LABEL)]` beside a path-routed History root and previews the literal `turn.context`. Labels follow the existing pattern: `Session`, `History`, and `Resources`.
- Preservation: `_is_preserved_turn` (`^## Message` in plan or `^## User Request` in report) routes a turn's `plan.md` and `report.md` into `session.context`.
- Surface to migrate: `turn.context` — 5 source files / 10 literals, 21 test files, 11 docs; `turn_context_threshold` — 3 src / 11 test / 4 docs; `max_turns_retention` — 3 src / 4 test / 4 docs. The directory-structure and payload-format spec edits are applied; component docs and the remaining specs (`interactive-session-workflow`, `plan-format`, `plan-format-validation`) still name the old manifest and keys.

## Scenarios

> As a session user, I want the token budget to bound only the current turn's working set, so large plans and reports never crowd out the files I just read.

```gherkin
Given a turn whose resources.context exceeds resources_context_threshold and whose history.context holds six turn pairs
When the next turn is planned
Then the working-set entries are pruned largest-first until the total fits
And all six history turn pairs remain
```

> As a session user, I want history bounded by turn count, so a long session keeps a predictable amount of reasoning.

```gherkin
Given a history.context holding eight distinct turn pairs
When auto-pruning runs with max_history_retention 7 and retention_batch 5
Then the oldest five turns are deselected and the newest three remain
```

> As a session user, I want a file I read to be visible in the next payload before it can be pruned.

```gherkin
Given turn N successfully reads ten files beyond the resource threshold
When turn N+1 renders its input.md
Then all ten files appear in input.md
And the prune made during turn N+1 can drop them from turn N+2's resources.context
```

> As a session user in a session turn directory, I want the context command and reviewer to recognize the split manifests.

```gherkin
Given a turn directory containing resources.context, history.context, ../session.context, and meta.yaml
When the context is gathered
Then the payload carries the Session, History, and Resources scopes
And the reviewer shows Session, History, and Resources roots
```

> As a session user, I want fresh projects to start from the measured defaults.

```gherkin
Given a project with no auto_pruning overrides
When the configuration is constructed
Then resources_context_threshold is 8000, max_history_retention is 7, and retention_batch is 5
```

## Edge Cases
- **Duplicate across scopes**: If a path is listed in both `session.context` and `resources.context`, then it is a single `Session`-scope item and never enters the budget, because dedupe prefers `Session`, then `History`, over `Resources`.
- **Preserved turn**: If a turn answers with `## Message` or its report carries `## User Request`, then its pair is admitted to `session.context` instead of `history.context`, because preservation keeps it out of the history retention count.
- **Prior record read as a resource**: If `resources.context` names this session's own `plan.md` or `report.md`, then it routes to Session History and stays a budget candidate, because only History-scope items count toward `max_history_retention`.
- **Retention disabled**: If `max_history_retention` is 0 or missing, then no history item is deselected, because a non-positive limit skips the retention heuristic.
- **Budget disabled**: If `resources_context_threshold` is 0 or missing, then no resource is deselected, because a non-positive threshold skips the budget.
- **Batch at or above ceiling**: If `retention_batch` meets or exceeds `max_history_retention`, then only the newest turn survives, because `max(1, ceiling - batch + 1)` clamps to one.
- **Legacy config key**: If config still names `turn_context_threshold` or `max_turns_retention`, then the keys are ignored and the new defaults apply, because the change is breaking and `_log_unknown_keys` logs and ignores undeclared sub-keys.
- **Legacy session directory**: If a turn directory still holds only `turn.context`, then it is not a detected session turn, because the gate requires the split manifests and no legacy read fallback is kept.
- **Missing manifest**: If `history.context` or `resources.context` is absent, then it reads as empty, because the robust manifest reads treat missing files as empty.
- **Deleted resource**: If a Resources-scope entry has git status `D`, then it is deselected with the deletion reason, because deletion pruning follows the working-set scope.
- **Validation failure**: If a History-scope report says `Validation Failed` and a later non-failing turn exists, then the pair is deselected, because validation pruning reads reports from History scope.

## Key Unknowns
- None — every question raised during discovery was resolved from the existing code and the 173-turn replay; the remaining risk is the measured migration surface listed under Impact.

## Impact
1. `[EXTEND]` `SessionRepository.resolve_context_paths` — read `session.context`, `history.context`, and `resources.context` into a three-scope map (`Session`, `History`, `Resources`), missing files read as empty.
2. `[MIGRATE]` `SessionService` (create_session, transition_to_next_turn, `_prune_context_paths`, `_manifest_rewrites`) — bootstrap and carry both turn manifests; prune coverage and MOVE/DELETE rewrites over both; harvest READ/CREATE/EDIT effects into `resources.context`; append the turn's `plan.md`/`report.md` into `history.context` unless preserved into `session.context`.
3. `[MIGRATE]` `ContextService` — dedupe precedence `Session` > `History` > `Resources`; partition over the three scopes; drop the `Turn` literal.
4. `[MIGRATE]` `SessionPruningService` — retention and validation over History scope, budget over Resources scope, settings renamed.
5. `[MIGRATE]` `session_cli_handlers.detect_session_context` — gate and returned scope map for the split manifests; the stateless export path is unaffected.
6. `[MIGRATE]` `session_orchestrator._validate_plan_with_context` and `validation_rules.helpers.is_path_in_context` — carry and accept the three scopes on both the carried-context and fallback paths.
7. `[MIGRATE]` `textual_plan_reviewer_*` — three scope roots, labels, token breakdowns, and manifest previews.
8. `[MIGRATE]` `config_schema` (`AutoPruningConfig`, `_FieldSpec`) and bundled `resources/config/config.yaml` — rename the two keys, set defaults 8000 / 7 / 5.
9. `[MIGRATE]` documentation still naming the old artifacts — architecture docs for session_service, session_pruning_service, config_service, session_cli_handlers, textual_plan_reviewer; specs `interactive-session-workflow`, `plan-format`, `plan-format-validation`.
10. `[PRUNE]` `SessionPruningService._record_turn_id` and the record-set branch in `_rank_budget_candidates` — delete once the budget sees only Resources scope.

## Deliverables
- [x] **Interface** - Rename `AutoPruningConfig` fields to `resources_context_threshold` (default 8000) and `max_history_retention` (default 7); update `_FieldSpec` entries; set the bundled `resources/config/config.yaml` defaults and comments; keep `retention_batch` (5).
- [x] **Harness** - Update shared test fixtures and doubles to write and read the three manifests and the `Session` / `History` / `Resources` scope map, so core suites can drive the split deterministically.
- [x] **Extend — Context service and validator accept split scopes** - `ContextService` dedupe precedence `Session` > `History` > `Resources` (keeping `Turn` ranked lowest until the seam flips) and partition over the three scopes, plus `validation_rules.helpers.is_path_in_context` and `session_orchestrator._validate_plan_with_context` carrying and accepting all three split scopes. Additive only: the seam still emits `Turn`, so pre-split tests stay green.
- [x] **Extend — Pruning service accepts split scopes** - retention counts and drops `History`-scope turn ids under `max_history_retention` / `retention_batch`; the budget drops `Resources`-scope entries largest-first under `resources_context_threshold`; the two legacy config reads are renamed. Keeps `Turn` handling until Cleanup so pre-split tests stay green.
- [x] **Extend — Reviewer accepts split scopes** - the TUI reviewer groups `Session` / `History` / `Resources` roots with their labels and token breakdowns, retaining `Turn` until Cleanup; the manifest preview follows the seam's written files.
- [x] **Migrate — Flip the seam to the split manifests** - `SessionRepository.resolve_context_paths` reads `session.context`, `history.context`, and `resources.context` into a three-scope map; `SessionService.create_session` and `transition_to_next_turn` bootstrap and carry both turn manifests, prune over both, and harvest READ/CREATE/EDIT effects into `resources.context`; `detect_session_context` gates on the split manifests and returns the three-scope map; update the seam-pinned tests.
- [x] **Migration — Docs and remaining callers** - update the specs (`interactive-session-workflow`, `plan-format`, `plan-format-validation`) and docs still naming the old artifacts, and any caller still naming `turn_context_threshold` or `max_turns_retention`.
- [ ] **Cleanup — Prune the legacy Turn scope** - remove `Turn` handling from `ContextService`, pruning, validator, and reviewer; delete `SessionPruningService._record_turn_id` and the budget record-set branch; delete the `turn.context` literal everywhere; delete superseded `Turn`-driven tests.

## Implementation Notes
- Breaking change, no legacy read fallback: existing session directories with `turn.context` are not read after the split; a user resumes with a fresh session directory.
- Defaults rationale: 7/5 holds depth parity with the reviewed session (5.88 vs 6.12 average pairs) for ~+11% projected tokens; 8,000 is the resource elbow (8k→10k buys one skipped read for ~2k tokens); `retention_batch: 5` stays because batching is the cache lever (31 prefix breaks vs 156 at batch 1).
- Keep the transition order: prune the carried manifests before harvesting this turn's READ/CREATE/EDIT effects. The cap governs the carried set; the served resources set sits above it (~10.4k at 8,000).
- No token cap on `history.context`, no cap on `report.md` renders, and no cap on `session.context` pins — this slice adds neither.
- Out of scope: context-window overflow handling (deferred by the user at turn 41).
- The spec edits for the directory layout and payload format are already applied in this slice; the remaining doc updates are part of Migration.
- **Harness as-built:** `context_scenarios.py` gained `split_context_scenario` / `SPLIT_SCOPES` plus the `HISTORY_DOCUMENT` / `RESOURCE_DOCUMENT` constants, always emitting the three `Session` / `History` / `Resources` scope keys, and both context builders now route their content fill through a shared `_file_contents_for` helper. `pruning_scenarios.py` gained `history_context` (History-scoped turn records), `resource_path`, and `resources_context` (Resources-scoped working-set items keyed by explicit token counts). The extension is purely additive: the two-scope `context_scenario`/`MIXED_SCOPES` and `Turn`-scope `turn_context`/`sequential_turn_context` builders stay byte-identical, so pre-split production-driving tests keep passing. The reviewer scenario's post-split shape and the pruning service's key reads are deferred to the Adapter and Core deliverables. Full suite green (3713 passed, 4 skipped).
- **Interface as-built:** `AutoPruningConfig` now declares `resources_context_threshold: int = 8000` and `max_history_retention: int = 7` with matching `_FieldSpec` entries and bundled `config.yaml` defaults; `retention_batch` stays 5. The key table in `config_service.md` was renamed in lockstep so `test_documentation_and_schema_declare_the_same_keys` stays green. The two legacy keys are no longer declared but still resolve through the live merged-dict walk if a user supplies them in YAML — the intended breaking-change behavior. Full suite green (3706 passed, 4 skipped).
- **Shared-seam re-partition (extend → migrate → prune):** `resolve_context_paths` is a shared seam (callers in `planning_service`, `session_orchestrator` ×2, plus both port declarations), and every consumer still keys on the literal `Turn` — `ContextService` (`can_upgrade`, `_partition_paths`), `SessionPruningService` (four scope filters), `is_path_in_context`, the reviewer helpers, `_validate_plan_with_context`, and `detect_session_context`. Flipping the seam first would route `Resources` into `## Session Resources`, silence retention and the budget, and drop path validation — a Systemic Regression. The remaining deliverables are re-ordered so each consumer accepts the split scopes (`Session`/`History`/`Resources`) while still honoring `Turn`, then the seam flips, then `Turn` and the record heuristics are pruned. The pruning extend also renames the two config reads to `resources_context_threshold` and `max_history_retention`.
- **Extend (ContextService + validator) as-built:** `context_service.py` gained a module-level `_SCOPE_RANK` table (`Session` 0, `History` 1, `Resources` 2, unknown 3, `Turn` 4) with `_scope_rank` and a shared `_winning_scopes` helper; both `_collect_items` (dedupe) and `_partition_paths` (bucketing) resolve each path to its highest-ranked scope, so a split scope upgrades a `Turn` item and a duplicate lands in the winning bucket. `_partition_paths` routes `Turn`/`Resources` to `## Resource Contents` and hoists `Session`/`History`/unknown into `## Session Resources` (own-history still goes to `## Session History`). `is_path_in_context` maps `check_session`→`Session`+`History` and `check_turn`→`Turn`+`Resources`; the validators ignore `context_paths` so the widen is additive. `_validate_plan_with_context` now groups selected `project_context.items` by `item.scope` and always emits the `Session`/`History`/`Resources`/`Turn` keys. Pre-split `Turn`-only behaviour stays byte-identical. New tests: split-scope partition, four order-controlled rank-dedupe cases, `is_path_in_context` split-scope flags, and the scope-grouped carried map. Full suite green (3720 passed, 4 skipped).
- **Extend (Pruning service) as-built:** `session_pruning_service.py` gained two module-level scope sets beside `_RECORD_FILENAMES` — `_HISTORY_SCOPES = {"Turn", "History"}` for validation and retention, and `_WORKING_SET_SCOPES = {"Turn", "Resources"}` for deletion and the budget. `_process_context_item` now gates deletion (`git_status == "D"`) on the working-set scopes before the history-scope validation filter; `_collect_turn_metadata` and `_map_turn_ids` filter on `_HISTORY_SCOPES`, and `_iter_budget_candidates` filters on `_WORKING_SET_SCOPES`. Both config reads were renamed in place (`auto_pruning.max_turns_retention`→`max_history_retention`, `auto_pruning.turn_context_threshold`→`resources_context_threshold`), and `_get_turn_context_threshold` became `_get_resources_context_threshold`; the record-vs-copy budget ranking is untouched until Cleanup. The shared `InMemoryConfigService` landed at `tests/harness/setup/fake_config_service.py`, and the retention-window suite's duplicate local fake was replaced by it; `pruning_scenarios.py` gained `turn_record_path` with `turn_path` delegating. New `test_session_pruning_split_scopes.py` (9 tests) pins History retention, Resources budget, scope non-overlap (History records escape the budget, Resources entries escape the retention count), deletion, validation-failure reporting, and the breaking rename (new keys honored, old keys ignored). The ten pre-split test files that pinned the old key names were migrated to the renamed keys; `test_config_schema.py`'s legacy-key guard stays. Full suite green (3730 passed, 4 skipped).
- **Extend (Reviewer) as-built:** `textual_plan_reviewer_logic.py` declared `RESOURCES_LABEL` and added it to `SECTION_SENTINELS` (so Alt+Down/Up section walk reaches the root), to `_is_context_data` (so `e` routes to the manifest preview), and to `check_action_logic`'s header tuple (so `edit_details` is enabled on the root). `textual_plan_reviewer_helpers.py` sums `resources_tokens` over selected `Resources`-scope items excluding own-history, appends an unconditional `• Resources` breakdown row gated on the five sentinels, and renders a **conditional** `Resources:` group (leaf label via `format_context_item_label`) only when `Resources`-scope items exist, mirroring the conditional History root so pre-split panels keep their exact group set and every index-slice/section-walk pin stays green with zero migration. `textual_plan_reviewer_previews.py` added the `RESOURCES_LABEL` → `resources.context` ("Resources manifest", "Resources context is unavailable for this plan.") dispatch. `Turn` stays fully intact; the seam still writes `turn.context`, so the Turn preview stays `turn.context`. Harness: `reviewer_context_scenarios.py` gained the `split` shape and `RESOURCE_ITEM_PATH`; `test_reviewer_context_scenarios_harness.py` pins the three split scopes. New `test_reviewer_split_scopes.py` (5 tests) pins the Resources root grouped with History/Session, the Resources item render, the `• Resources` breakdown row (unit + live detail map), and the `e`-opened `resources.context` manifest. Full suite green (3736 passed, 4 skipped).
- **Migrate — Flip the seam as-built:** `SessionRepository.resolve_context_paths` now reads `session.context`, `history.context`, and `resources.context` into a three-scope map (`Session`, `History`, `Resources`), missing files reading as empty. `SessionService.create_session` bootstraps both turn manifests; `transition_to_next_turn` carries both, prunes across both plus `session.context`, rewrites MOVE/DELETE effects into both, harvests READ/CREATE/EDIT effects into `resources.context`, and appends the turn's `plan.md`/`report.md` to `history.context` unless the turn is preserved into `session.context` (pruning still precedes harvest, so the cap governs the carried set). `session_cli_handlers.detect_session_context` gates on `history.context` + `resources.context` + `../session.context` + `meta.yaml` and returns the three-scope map; the stateless export path is unchanged. All 27 seam-pinned tests were migrated across unit, integration, and acceptance batches; two needed substantive rewrites rather than renames — `test_generate_plan_logs_input_and_uses_agent_prompt`'s ordered `read_file.side_effect` list became name-keyed because the third manifest read exhausted it, and `test_global_budget_keeps_a_turn_record_over_a_larger_copy` became `test_budget_prunes_a_large_resource_while_keeping_history_records` because records are now budget-immune by scope rather than by the deleted ranking. Left for Cleanup, not Migration: the 7 empty `turn.context` seeds in `test_session_orchestration_integration`, the 3 `turn.context` touch-tests in `test_session_management`, the reviewer `Turn` preview, and the orchestrator comment. Full suite green (3736 passed, 4 skipped).
- **Migrate — Docs and remaining callers as-built:** `interactive-session-workflow.md` now names `resources.context` (working set), `history.context` (prior turn records), and `session.context` across the diagram, context hierarchy, `teddy context` aggregation, transition carry/harvest/append steps, and replan sections, with the config bullets renamed to `auto_pruning.resources_context_threshold` (default `8000`) and `auto_pruning.max_history_retention` (default `7`, batch `5`). `plan-format.md` (MOVE/DELETE) and `plan-format-validation.md` (PRUNE target) point at the split live manifests and the working set. `session_cli_handlers.md` gate is now four-file (`history.context`, `resources.context`, `../session.context`, `meta.yaml`) returning `{History, Resources, Session}`. `session_service.md` robust-read covers both turn manifests and coverage-aware pruning/transition rewrite cover all three. `session_pruning_service.md` renames the retention/budget keys and scopes and rewrites the budget heuristic to the scope split (working-set items largest-first; history records budget-immune). `textual_plan_reviewer.md` line 34 renames to the Resources root / `resources.context` / node. No `src` caller names the old config keys (only intentional legacy-guard tests and historical slice/release docs); the two `src` remnants (`textual_plan_reviewer_previews.py:389` Turn preview, `session_orchestrator.py:359` comment) and the reviewer doc's `Turn` scope-label mentions stay for Cleanup. Full suite green (3736 passed, 4 skipped).

## Verification
1. **Split manifests exist:**
   Run `uv run teddy start "smoke the split manifest" -a Developer -m "Reply with a single-line Message and stop."`.
   Inspect `.teddy/sessions/<session_name>/01/`: confirm `history.context` and `resources.context` exist and `turn.context` does not.
2. **Defaults:**
   Inspect `src/teddy_executor/resources/config/config.yaml`: confirm `resources_context_threshold: 8000`, `max_history_retention: 7`, `retention_batch: 5`, and no `turn_context_threshold` or `max_turns_retention`.
3. **Read-then-prune cycle:**
   Run a session turn that reads several files and execute the plan.
   Open the next turn's `input.md` and confirm those files render under `## Resource Contents`; then confirm the following turn's `resources.context` no longer lists the over-threshold ones while older turn pairs remain under `## Session History`.
4. **Reviewer:**
   Open an interactive plan review in a session turn.
   Confirm the Context tree shows `Session:`, `History:`, and `Resources:` roots, and that Enter/e on the `Resources:` root opens `resources.context`.
