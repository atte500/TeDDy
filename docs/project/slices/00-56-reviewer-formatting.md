# Slice: Reviewer Panel Formatting and Edit Routing
- **Status:** Completed
- **Milestone:** Ad-hoc (00)
- **Depends On:** None
- **Specs:** None
- **Prototype:** [TUI reviewer formatting proof](../../../spikes/debug/tui-reviewer-formatting/02-formatting-fixes-proof.py)
- **Component Docs:** [TextualPlanReviewer](../../architecture/adapters/inbound/textual_plan_reviewer.md), [Money](../../architecture/core/utils/money.md), [Shared Path Utilities](../../architecture/core/utils/paths.md), [PlanningService](../../architecture/core/services/planning_service.md), [PromptManager](../../architecture/core/services/prompt_manager.md)
- **Scope Slug:** `reviewer-formatting`

## Goal
Make the plan reviewer's tree, detail panel, and edit routes agree with the console on one gutter, one row set per payload, and one edit target per node, so a reviewer reading the panel before approving a plan is never shown a row that means something else.

## Context
Each defect is an independently authored shape rather than a regression, and each fix was proven in an anchored replica of the shipping module; the eight proofs and their readings are recorded in [the Case File](../../debugging/68-tui-reviewer-panel-formatting.md) and reproducible with the linked proof script.

- `textual_plan_reviewer_helpers.py`: `format_system_prompt_label` and `format_context_item_label` prepend two literal spaces that stack on the tree guide, so context rows sit two cells right of sibling rows at equal depth. `format_node_label` hard-codes `:` in all three branches (running, executed, pending). `populate_context_detail` funnels every non-item, non-persona payload through one aggregate branch emitting `Total Context`, four `•` category rows, `Model`, `Provider`, and `Session Cost`.
- `textual_plan_reviewer_logic.py`: `is_system_node` is exactly `data == SYSTEM_LABEL or is_persona_leaf(data)`, so the persona leaf inherits the System row's picker branch. `check_action_logic` gates `edit_details` for `SESSION_LABEL`/`TURN_LABEL`/system nodes only, so `HISTORY_LABEL` never enables the binding although `edit_action_logic` already routes it onward.
- `textual_plan_reviewer_previews.py`: `open_context_node` sends every system payload to the picker, and `_context_target_path` has no `HISTORY_LABEL` or persona-leaf branch.
- `textual_plan_reviewer_widgets.py`: `build_tui_css` documents that only the pane containers declare padding, yet Textual's `Markdown` widget carries `padding: 0 2 0 2`, which places `#rationale-content` at `content_region.x = 96` against `ParameterDetail` at `94`. An ID selector outranks the type selector, so one `#rationale-content` reset closes the two-cell gap.
- `core/utils/money.py`: owns `format_cost_usd` and `resolve_session_cost`, the one money standard. The console's cached share is four inline conjuncts plus `min(100, round(...))` inside `planning_service._display_telemetry`, so the reviewer reproducing it by hand would be the second hand-rolled copy.
- `ISessionManager.load_turn_meta(turn_dir)` returns a turn's `meta.yaml`, where `cumulative_prompt_tokens`/`cumulative_cached_tokens` already carry the pair behind that share. `ReviewerApp` already holds the manager (`self._session_manager`) and `Plan.plan_path` names the reviewed turn, so the figure is derivable inside the adapter with no port widening.
- Prompt resolution applies one selection rule in two places: `prompts._search_prompt_in_dir` filters `Path` entries by casefolded stem then calls `prefer_markdown`, and `PromptManager._find_prompt_file` filters `IFileSystemManager` names the same way. The persona route needs that rule too, and a third copy in the adapter is what a shared helper prevents.
- `PromptManager.fetch_system_prompt` resolves `<session_root>/<agent>.md` before any lazy re-composition, so that session-root file is the persona leaf's real edit target. Its resolver compares stems casefolded, which is why a capitalised guess is not resolution: macOS answers `exists()` for the wrong casing and hides the difference.

## Scenarios
> As a reviewer, I want the detail panel to describe only what my cursor points at, so that I can read a node's own facts without filtering another node's rows out.

```gherkin
Given a session with a populated context, a resolved model, and a recorded cost with cached tokens
When I move the cursor to the Context root
Then the panel shows the total labelled Context, one combined Model row, and Session Cost carrying its cached share
```

> As a reviewer, I want a context row to line up with the rationale rows beside it, so that the two panes read as one column.

```gherkin
Given the reviewer with a context item and a rationale section
When I park the cursor on the context item and then on the rationale section
Then the rationale text starts at the same gutter as the parameter rows
```

> As a reviewer, I want the persona leaf to open the prompt file the session actually uses, so that editing it changes what the next turn reads.

```gherkin
Given a session whose root holds developer.md
When I press e on the persona leaf beneath System
Then the editor opens the session-root developer.md and no persona picker appears
```

## Edge Cases
- **Unrecorded cost**: If `session_cost` is `None` or a recorded `0.0`, then no cached share renders, because an unmeasured turn and a free provider are different facts.
- **Zero token pair**: If either cumulative token count is zero, then no cached share renders, because a ratio over zero is not a measurement.
- **Cached share ceiling**: If cached tokens exceed prompt tokens, then the share renders as `100% cached`, because the console already clamps with `min(100, ...)`.
- **Provider-less model**: If the model carries no provider prefix, then the combined row renders the bare name, because `split_model_identity` reports `unknown` rather than inventing one.
- **Unresolved identity**: If no model was resolved, then the combined row reads `Unknown` and no `Provider` row exists.
- **Category root**: If the cursor sits on `System`, `Session`, `Turn`, or `History`, then the panel renders the total plus the four category rows and neither model nor cost, because those facts belong to the session, not to a category.
- **Payload matching neither branch**: If a payload is neither the Context root nor a category label, then only the total renders, because the total is appended before the dispatch.
- **Missing turn handle**: If the plan carries no `plan_path`, then the share is omitted and the History route reports unavailability, because a `--plan-content` run names no turn directory.
- **Non-mapping metadata**: If `load_turn_meta` answers something that is not a mapping, then the share is omitted, because a test double must not be coerced into a figure.
- **Persona file casing**: If the session root holds the prompt under a different casing than the payload's agent name, then the on-disk spelling is opened, because resolution compares stems casefolded.
- **Stale sibling extension**: If both `agent.md` and `agent.xml` exist, then the Markdown file is opened, because `prefer_markdown` owns that tie.
- **Action row states**: If an action is running, executed, or pending, then each branch renders the type and its summary separated by an en dash, because one separator per row shape keeps the three branches readable alike.

## Key Unknowns
None. Every unknown was resolved by the sandbox proof in `spikes/debug/tui-reviewer-formatting/`: the gutters were measured while both panes were visible, all four cached-share branches and all three action branches were exercised, and both new edit routes were driven through the real reviewer with the on-disk prompt spelling asserted.

## Impact
1. `[EXTEND]` `core/utils/money.py` — add `format_cached_share(cost, prompt_tokens, cached_tokens) -> str` beside the existing money helpers, reproducing the console's guard and rounding verbatim.
2. `[EXTEND]` `core/utils/paths.py` — add `match_prompt_stem(candidates, agent_name)`, the pure casefolded-stem selection that `prefer_markdown` already completes.
3. `[MIGRATE]` Console and prompt resolvers — `PlanningService._display_telemetry` calls `format_cached_share`; `PromptManager._find_prompt_file` and `prompts._search_prompt_in_dir` delegate their stem filter to `match_prompt_stem`. Public contracts are unchanged; only the internals move onto the shared rule.
4. `[MIGRATE]` `textual_plan_reviewer_helpers.py` — drop the two literal prefixes, switch the three action branches to the en dash, and branch `populate_context_detail` on the payload with the cached share read from `ISessionManager.load_turn_meta`.
5. `[MIGRATE]` `textual_plan_reviewer_logic.py` / `textual_plan_reviewer_previews.py` — introduce `is_system_row` for routing while `is_system_node` keeps classifying payloads for `_is_context_data`, widen the `edit_details` gate to `HISTORY_LABEL`, and route the persona leaf and History root to real files.
6. `[MIGRATE]` `textual_plan_reviewer_widgets.py` — declare `padding: 0` on `#rationale-content` so the sole non-pane padding declaration is an explicit reset.

### Tests to migrate
Every module below pins a shape this slice retires, so it moves inside the deliverable that causes the change and the suite stays green at each commit.

| Module | Pinned shape | Becomes |
| --- | --- | --- |
| `test_textual_plan_reviewer_helpers.py` | `Total Context` plus a separate `Provider` row on the `CONTEXT_ROOT` payload (four call sites) | `Context` with one combined `Model`; the four `•` rows assert on a category-label call |
| `test_context_display_helpers.py` | `Total Context`, reached with a `None` payload | `Context` via the `CONTEXT_ROOT` constant, and the sentinel total keeps its own assertion |
| `test_reviewer_app_context_previews.py` | `Total Context` and the four rows inside the rendered pane (two tests) | root asserts `Context`/`Model`/`Session Cost`; the breakdown asserts on a category root |
| `test_reviewer_app_agent_switch.py` | `details["Model"]` and `details["Provider"]` read while parked on the System row (three tests) | one `Model` row on the Context root holding `provider/name` |
| `test_reviewer_app_context_actions.py` | openable-node gate over Session, Turn, and System | gains `HISTORY_LABEL`, and the persona leaf gains `edit_details` |
| `test_reviewer_app_core.py` | `"EXECUTE: ls"` and `"  src/core.py"` | an en-dash action row and a prefix-free context row; the `System:`/`Session:` section labels stay as they are |
| `test_tui_label_formatting.py` | `"CREATE: test.txt"` | `"CREATE – test.txt"` |
| `test_reviewer_stylesheet.py` | `"padding" not in stylesheet["#rationale-content"]` | `padding == "0"`, the explicit reset rather than an absent declaration |
| `test_ai_telemetry.py` | the pinned cost lines, and only the *absence* of `% cached` for a zero token pair | the resumed-turn scenario seeds the cumulative pair and asserts `$0.0500 (25% cached)`, pinning the positive branch the extraction now owns |

## Deliverables

- [x] **Core** - Add `format_cached_share` to `core/utils/money.py` covering the recorded-cost guard, the zero token pair, the clamping, and the empty suffix.
- [x] **Core** - Add `match_prompt_stem` to `core/utils/paths.py` covering the casefolded match, the Markdown-wins tie, and the no-match case.
- [x] **Migration** - Route `PlanningService._display_telemetry`, `PromptManager._find_prompt_file`, and `prompts._search_prompt_in_dir` through the two new helpers, keeping every existing assertion green.
- [x] **Adapter** - Drop the literal label gutters in `format_system_prompt_label`, `format_context_item_label`, and the empty-scope `(None)` placeholder, migrating the `"  src/core.py"` expectation in `test_reviewer_app_core.py`.
- [x] **Adapter** - Switch all three `format_node_label` branches to the en dash separator, migrating the colon expectations in `test_reviewer_app_core.py` and `test_tui_label_formatting.py`.
- [x] **Adapter** - Branch `populate_context_detail` so the Context root renders the total, the combined `Model`, and the cached share, category roots render the total plus the breakdown, and any other payload renders the total alone, migrating the `Total Context` and `Provider` assertions across the four modules that pin them.
- [x] **Adapter** - Add `is_system_row`, widen the `edit_details` gate to `HISTORY_LABEL`, and route the persona leaf to its session prompt file and the History root to the reviewed turn's `input.md`, extending the openable-node gate test.
- [x] **Adapter** - Declare the `#rationale-content` padding reset and invert the stylesheet assertion that currently requires the declaration to be absent.
- [x] **Refactor** - Consolidate the migrated test modules onto the shared reviewer harness seams and delete assertions that pin the retired shapes.
- [x] **Env** - Add `.githooks/check_reviewer_formatting.py`, register it in the `manual` stage, run it as its own CI quality step, and record it in `ARCHITECTURE.md`.

**Ordering deviation:** Env lands last rather than first. The canonical order places Env ahead of Interface only when tooling must exist for tests to run, and this hook is the opposite case: it is an advisory ratchet that reports two live violations until the adapter deliverables land, so installing it first would make it fail on arrival. No deliverable depends on it.

## Implementation Notes

### `format_cached_share` (Core)
Added to `core/utils/money.py` as the fourth public helper, next to `format_cost_usd`, `resolve_session_cost`, and `_recorded_amount`. The guard and the rounding were reproduced from `PlanningService._display_telemetry` verbatim rather than re-derived: `cost is None or cost <= 0` first, then `prompt_tokens <= 0 or cached_tokens <= 0`, then `min(100, round(cached_tokens * 100 / prompt_tokens))`, returning either ` (NN% cached)` or an empty suffix.

The order of the two guards is load-bearing. Testing the cost first means an unmeasured turn renders nothing at all, so a provider that reports cached tokens against an unpriced model cannot produce an orphaned suffix. Collapsing the pair into one conjunction would have hidden that.

The Red step failed with the exact expected `ImportError: cannot import name 'format_cached_share'`, and the Green step reported `21 passed` — the nine pre-existing money tests plus eight branch cases: 25%, 33%, the exact 100% ceiling, a clamped over-100% report, an unrecorded `None`, a recorded `0.0`, and each zero half of the token pair.

Nothing in `src/` calls the new helper yet, which is what makes this commit additive: `_display_telemetry` still carries its own copy until the Migration deliverable routes it here, and the acceptance telemetry tests that pin the console cost lines therefore stay green unchanged.

### `match_prompt_stem` (Core)
Added to `core/utils/paths.py` directly after `prefer_markdown`, which it delegates the same-stem tie to. The rule it encodes is the one both resolvers already implemented by hand: filter candidates by `Path(candidate).stem.casefold() == prompt_name.casefold()`, then let `prefer_markdown` pick the Markdown file when a stale sibling shares the stem.

The helper needed no twin for its two future callers. `paths.py` already declares `_T = TypeVar("_T", str, Path)` for `prefer_markdown`, and `Path(candidate).stem` accepts both a `Path` and a bare name, so one function serves `prompts._search_prompt_in_dir` (iterating `Path` objects from `iterdir()`) and `PromptManager._find_prompt_file` (iterating name strings from `IFileSystemManager`) while returning the caller's own type. A hand-rolled conversion at either call site would have reintroduced exactly the drift this slice removes.

Resolution must select from the candidates actually present, never from a guessed file name. The Case File recorded why: macOS's case-insensitive filesystem answers `exists()` for a capitalised guess and thereby hides the difference between the spelling on disk and the spelling in the payload, which is what made the persona leaf hand the editor `Developer.md` while the session held `developer.md`.

The Red step failed with the exact expected `ImportError: cannot import name 'match_prompt_stem'`, and the Green step reported `20 passed` — the eleven pre-existing path tests plus nine branch cases: a non-Markdown match, an exact match, two case variations of the same name, the Markdown-wins tie across extensions, an uppercase `.MD` suffix, a missing name, an empty candidate list, and `Path` candidates keeping their type.

### Migration onto the shared helpers
Three delegations, verified against a fixed baseline of `30 passed` across the four modules that pin the touched behaviour, then re-verified as `30 passed` afterwards.

`PlanningService._display_telemetry` had its four-conjunct guard and its `min(100, round(...))` replaced by one `format_cached_share(session_cost, cumulative_prompt, cumulative_cached)` call over the same `int(self._safe_float(...))` pair. `PromptManager._find_prompt_file` had its stem filter and its `prefer_markdown` call replaced by one `match_prompt_stem(self._file_system_manager.list_directory(directory), agent_name)` call. `prompts._search_prompt_in_dir` kept its `is_file()` guard at the call site and handed the surviving entries to the same helper, because `match_prompt_stem` compares stems but cannot exclude a directory that shares one.

The finding that shaped the tests is a negative result. The positive console cached-share suffix was **unpinned**: `test_ai_telemetry.py` asserted only the cost figure and `test_cache_telemetry_wiring.py` only the absence of `% cached` for a zero token pair. Migrating onto `format_cached_share` would therefore have been guarded on the zero branch alone, so a later drift in the shared helper could leave both surfaces wrong with every suite green — the exact failure the single-sourcing exists to prevent. `test_pre_response_telemetry_sequence` was the right site because it already seeded a resumed turn's `meta.yaml` and asserted the rendered Session Cost line; it gained the cumulative pair and a tightened `$0.0500 (25% cached)` assertion, which passes against the inline console logic before the rewire and against the helper after it. No new test file was created, per the Migration rule.

### Literal label gutters
Three literals left `textual_plan_reviewer_helpers.py`: `format_system_prompt_label`'s return, both `format_context_item_label` returns, and `build_context_section`'s `(None)` placeholder for an empty scope group.

The placeholder was not in the deliverable's original wording and is a deliberate widening. It is the same authored shape at the same tree depth as the rows it stands in for, so leaving it would align every item while pushing the placeholder shown for an empty scope two cells to their right, which is the drift this deliverable removes. It was pinned only as a substring (`"(None)" in session_leaves[0]`), so no assertion moved.

The migrated expectation is `str(file_node.label).startswith("src/core.py")` rather than a tightened substring. The old check asserted `"  src/core.py" in str(file_node.label)`, which `"src/core.py"` also satisfies, so a naive swap would have produced no Red at all; the invariant is that a formatter reserves no gutter of its own, and only a leading-character check can state it. The Red printed the rendered label `'  src/core.py [M] 1.2k'`, which also confirmed `str(node.label)` is plain text rather than markup.

New regression coverage is `test_a_tree_label_reserves_no_gutter_of_its_own`, parametrized over the persona leaf and both context-item branches, so the contract each formatter owes the tree guide is asserted per branch and the Case File's ordered structural hook later has a test to mirror.

No comment explains the absence of the prefix in the source: the test states the invariant in prose and in an assertion, and a second prose copy would rot.

Verification: `22 passed` across the two Red modules with no assertion loosened, and `465 passed` for the whole inbound adapter suite, proving no other inbound test pinned the retired indentation.

### Banned doubles surfaced by staging
The commit was blocked by Ruff's `TID251` rule on two `from unittest.mock import MagicMock` imports in `test_reviewer_app_core.py`: one at module scope and one re-imported inside a later test. Neither was introduced here. Touching the file for the label assertion staged it for the first time, which is when the ban first saw it.

All seven `MagicMock()` call sites moved to `spec_mock` bound to the real dependency types (`ConsoleToolingHelper`, `ActionDispatcher`, `IFileSystemManager`), and both imports are gone. `spec_mock` is the harness's contract-bound double for a double handed straight to a constructor; `register_mock` was not the tool here because nothing resolves these through the container, and the sibling module's `create_autospec(ReviewerApp, instance=True)` mocks the app itself, which is a different shape. Every configured attribute was checked against the real classes first, because a spec rejects a name its target does not declare.

The migration is behaviourally inert: `22 passed` before and after, with no assertion edited.

`test_tui_label_formatting.py` still holds a bare `MagicMock`, which Ruff will reject the moment that file is staged. It belongs to the next deliverable rather than this one, so it stays out of this commit.

### Action row separator
All three `format_node_label` branches now render `{type_str} – {summary}`. The token occurred exactly three times in the helpers module and nowhere else, so one `Match All` edit covered the running, the executed, and the pending branch together; three hand edits could have silently missed one.

The separator is inline in the three f-strings rather than a module constant. It is a presentation detail of one function's three branches, and no other module has a reason to name the glyph, which is also the shape the sandbox proof pinned.

`test_tui_label_formatting.py`'s bare `MagicMock` was **deleted** rather than spec-mocked. `ActionType` is `class ActionType(str, Enum)` and `ActionData.type` is annotated `str`, so a real `ActionData(type=ActionType.CREATE, params={}, description="test.txt")` satisfies the annotation while still driving the formatter's `hasattr(action.type, "value")` branch. A real domain object proves the stringification every reviewer row takes, and it removes the `TID251` wall this file would otherwise have hit on staging — the same wall that blocked the previous deliverable.

That migration forced one assertion to be reshaped. The old negative check named the deleted fixture class; with a real enum the honest form is `"ActionType" not in label`, because Python renders `str(ActionType.CREATE)` as `"ActionType.CREATE"`. Keeping the old spelling would have pinned deleted code.

Two pre-existing facts bounded the Red step. `get_action_summary` reads `action.description` before falling back to `params`, which is why the fixture needs no `params` entry. And no third module pinned the colon: `test_reviewer_move_delete_rendering.py` asserts only label ordering by index, and `test_tui_content_harvest.py`'s `CREATE:`/`EXECUTE:` occurrences are docstrings.

The en dash is introduced by this fix, not matched from the console. `cli_formatter` still renders `[SKIPPED] {type}: {reason}` with a colon, so the reviewer's action rows now deliberately differ from the skip narration.

### Context panel payload dispatch
`populate_context_detail`'s aggregate branch was one unconditional block that appended the total, all four breakdown rows, `Model`, `Provider`, and `Session Cost` for every payload the panel received, which is why the Context root, each scope root, and the History root rendered alike. It now dispatches three ways.

The total is appended **before** any dispatch, so a payload matching neither branch renders `Context` alone rather than the whole block; the no-branch test pins exactly that with a `None` payload and an exact one-key list. `CONTEXT_ROOT` returns early with one combined `Model` row and a `Session Cost` carrying `format_cached_share`. The four category labels are then the only payloads that reach the breakdown rows, so a scope root states the total plus the four `•` rows and nothing about the model or the cost.

`_session_usage` reads the manager and the plan path through a `getattr` chain with defaults, because `test_context_display_helpers.py` builds the app with `create_autospec(ReviewerApp, instance=True)`, whose spec omits `__init__`-assigned attributes: a direct attribute read would raise there rather than degrade. It also rejects a non-`Mapping` metadata answer, because a `spec_mock(ISessionManager)` returns a sentinel path mock whose `int()` coercion is a fabricated token count. Absent metadata must yield `(0, 0)` and an empty suffix, never a percentage.

`_model_label` collapses the two former rows into one identity. It needs only the `provider == "unknown"` branch: `split_model_identity` already maps a `None` or empty model to `("Unknown", "unknown")`, so a separate falsy guard would be dead code.

Two Red-step facts cost a turn each and are worth recording. The migration's substring assertions had to become exact key-list comparisons, because `"Context" in content` is vacuously true for `"Total Context"` and the old check would have passed against the retired label. And the first Green attempt failed without touching the file: one script performed five multi-line anchored replacements and then certified itself with bare `assert text.count(...) == 1`, and an anonymous `AssertionError` cannot be attributed after the fact. The recovery was a read-only count diagnostic followed by five `EDIT` actions, which validate their FIND block against the file before executing. Multi-region production edits belong in `EDIT`.

The net test delta is +5, not the +6 the Red plan predicted: the single model/provider/cost test became a three-parameter combined-`Model` test plus a separate cost test (+3), the cached-share and no-branch tests added two (+2), and the placeholder test was renamed rather than added. Three tests passed at Red as expected: the cost and unrecorded-cost tests pin invariants the aggregate already satisfied, and the unresolved-identity case already rendered `Unknown`.

### Edit routing: the gate split and both routes
This deliverable's Red took four attempts, and only the last one was usable. The first three reported `find_node` lookup failures rather than assertions, because the `History` node exists only when some item satisfies `is_session_history_path(path, session_root)` and no fixture in the suite held one: every module passed `src/app.py`-shaped paths under a root named `session`.

The shape was then probed instead of derived, which is what finally settled it. A root named `session` satisfies nothing: `is_own_session_path` opens with `is_session_file_path`, which is `"sessions/" in path`, so `get_session_history_display_name` short-circuits to `None` before its regex ever runs. Rooted at `.teddy/sessions/demo`, the probe read `history=True, own=True, display='Turn 1: Plan'` for `<root>/01/plan.md` and `False` for `meta.yaml` and any non-session path, with sort keys ordering `initial_request.md` at `(0,0)` before `01/plan.md` at `(1,1)` before `01/report.md` at `(1,2)`.

The scope question resolved against intuition. `_collect_items` assigns `scope` straight from the `scoped_paths` dict key, so a production history item carries `Session` or `Turn`, and `populate_context_detail` partitions history by path alone — `session_tokens` and `turn_tokens` both exclude the positive predicate, `history_tokens` keeps it. A `"History"` scope value would therefore have been shadow logic that the builder never reads, so the fixtures use the default `scope="Session"` with a `01/plan.md` path.

`is_system_node` kept its body deliberately. It is exactly `data == SYSTEM_LABEL or is_persona_leaf(data)`, which is the right classification for `_is_context_data` because the row and the leaf are both context payloads; rewriting it to fix routing would have broken classification. The new `is_system_row` carries the row-only predicate and only the two routing sites consume it.

The gate could not simply swap one predicate for the other. Replacing `is_system_node` with `is_system_row` outright would have silenced `edit_details` on the persona leaf — turning a route the reviewer should gain into one it silently lost — so the leaf gained its own explicit branch, and the red assertion that reads `False is True` at the `HISTORY_LABEL` stop guards precisely that regression.

`open_context_node` now dispatches on `is_system_row`, so the leaf falls through to `_context_target_path`, which gained two branches. `HISTORY_LABEL` resolves `<plan_path>/../input.md` and notifies `"History is unavailable for this plan."` when the plan names no turn directory, mirroring the Turn branch's shape. The persona leaf resolves through `match_prompt_stem` over an `is_file()`-filtered listing of the session root, which keeps the casefolded-stem rule and the `prefer_markdown` tie in their one home; the filter stays at the call site because `match_prompt_stem` compares stems and cannot exclude a directory that shares one.

`_context_target_path` could not survive as one if-chain. Four label branches, each contributing a notify-then-`None` return plus a resolved-path return, reached complexity 12 against the configured 9 and twelve returns against Ruff's default 6. Turn and History differed only in filename, subject, and notice text, so they share `_resolve_turn_file`; Session and the persona leaf each became their own resolver, `_resolve_session_manifest` and `_resolve_persona_prompt`. The remaining dispatch is a five-way lookup plus a trailing `None`, with every notification string preserved verbatim because this module's tests pin them exactly. Behaviour is unchanged: `9 passed` in the routing module and `3046 passed, 5 skipped` unfiltered both before and after the extraction.

Verification: `9 passed` across the routing module — the four that were red plus the five that already held — and `3046 passed, 5 skipped` unfiltered, which is 3043 from the previous deliverable plus the three route tests added here.

### The rationale padding reset
One declaration closes the last gutter: `#rationale-content { padding: 0; }` inside `_TUI_CSS_TEMPLATE`. Textual's `Markdown` widget ships `padding: 0 2 0 2` of its own, which the pane container's inset cannot reach, so the rationale view started two cells right of the `ParameterDetail` rows beside it. An ID selector outranks the type selector, so the reset wins without touching `_INSET_SENTINEL` or either pane rule.

This deliverable was a one-line fix with a non-obvious test shape, and the shape is the part worth recording. `#rationale-content` did not gain an assertion; it changed **category**, from a selector that must declare nothing to one that must declare an explicit zero reset. So `CHILDREN_WITHOUT_INSET` narrowed from three selectors to `("ListItem", "Tree")` — both of which genuinely declare no padding — and the new invariant got its own named test rather than a loosened loop. Leaving the selector in the loop would have asserted the opposite of the new contract.

The assertion reads `padding` through `.get()` deliberately. `stylesheet["#rationale-content"]["padding"]` would raise a bare `KeyError` from the parser if a future change dropped the declaration, naming no selector; `.get()` plus `assert padding == "0", "#rationale-content"` fails as an attributable assertion instead. The Red step printed exactly that: `1 failed, 7 passed`, with `AssertionError: #rationale-content` and `assert None == '0'` — one failure, the intended one, and the narrowed loop still green.

`build_tui_css`'s docstring had to move with the code. It stated that "a child that declared its own would put that row back on a different gutter", which this fix made false: a child now declares padding, and the value is zero. The replacement states the narrower rule that survives — a *non-zero* child declaration is the drift — and names the single exception with its reason, that `Markdown` ships two cells the inset cannot reach. Comment Hygiene applies here precisely because the old sentence would have described a file that no longer exists.

The Case File's mounted gutter measurement is deliberately **not** a test. It needs both panes visible inside one mounted app so the offset compares two rendered panes rather than a hidden widget reporting the screen origin, and mounting a live app to check a stylesheet declaration would import a layout dependency into a declaration contract. The proof script keeps the measurement; the stylesheet assertion is its deterministic form.

Verification: Red `1 failed, 7 passed` with the attributable assertion, Green `8 passed`, and `3047 passed, 5 skipped` unfiltered — 3046 from the routing deliverable plus the one new reset test. `ruff check` reported `All checks passed!` and `ruff format` left both files unchanged.

### Consolidating the detail-pane readers
The duplicated reader was larger than the working note claimed: `_detail_map` existed four times across three modules — `_detail_map(pane: list)` in `test_textual_plan_reviewer_helpers.py`, `_detail_map(app)` in `test_reviewer_app_agent_switch.py`, and two identical inline comprehensions in `test_reviewer_app_context_previews.py` — plus two key-list assertions in the previews module that re-derived the same traversal to read only the keys. Six sites, one traversal.

`read_detail_rows(items)` in `tests/harness/observers/detail_pane_reader.py` is the one home, placed beside `stylesheet_parser.py` and duck-typing on `DetailItem` exactly as the helpers copy did. Every pane a reader walks is either a plain list (`root_pane = []`, `scope_pane = []`, `pane = []`) or an `app.query(DetailItem)` result, so one iterable-taking signature covers both and no widget-versus-list branch was needed. Five unit tests pin it in `tests/suites/unit/test_detail_pane_reader.py`: a keyed pair, render order preserved, a non-`DetailItem` entry skipped, a repeated key keeping the last row, and an empty pane reading as `{}`.

A new test file inside a Refactor deliverable needs saying. `ARCHITECTURE.md` makes the Test Harness a first-class boundary that requires its own unit tests, with `test_stylesheet_parser.py` as the precedent, and the "a Refactor writes no new tests" rule governs behaviour changes rather than the creation of a new harness seam. Those five tests are also the equivalence proof for the six sites they replace, which is what let the migration land without re-asserting any panel's content.

The pre-migration scan was mandatory rather than cautious. Deleting the helpers copy orphans its `DetailItem` import, because its only other use sat inside the deleted body, and an orphaned import is an `F401` that `Ruff Linter` turns into a reverted commit. The agent-switch module is the opposite case: the local helper goes but `DetailItem` stays, because all three call sites now hand `app.query(DetailItem)` to the shared reader, and `Any` survives five other uses. The previews module keeps its import at all four sites, and its two key-list assertions became `list(read_detail_rows(...))`, which preserves both the order and the key set they asserted.

The navigation fixture was neutralised, not rerouted. `test_section_navigation.py` hand-built `"  src/core.py"` as the leaf label its reveal test expands toward; that label is a fixture, not a formatting claim, so the honest fix is `"src/core.py"` carrying no gutter at all. Sending it through `format_context_item_label` would have coupled a navigation test to a formatter it does not exercise.

Verification: `ruff check` reported `All checks passed!` and `ruff format` left all five files unchanged; the five affected modules reported `54 passed`, and the unfiltered suite reported `3052 passed, 5 skipped` — 3047 from the padding reset plus the five new observer tests.

One debt is deliberately not paid here. `_session_usage` reads `cumulative_prompt_tokens`/`cumulative_cached_tokens` as literals while `TURN_USAGE_META_KEYS` declares that pair, and `planning_service` plus `session_service` hand-write the same names. Single-sourcing it spans production modules well outside this deliverable's test-module boundary, so it is recorded under [Milestone 6](/docs/project/milestones/06-cross-cutting-consolidation.md)'s Requirement 1 instead of being folded into a consolidation of test readers.

### The reviewer-formatting gate
`.githooks/check_reviewer_formatting.py` carries two clauses, each naming the shape it rejects.

The **label clause** walks the AST of every `format_*_label` function and reports a return whose leading literal starts with a space. AST rather than line matching, so a literal split across lines is still caught, and the report names the enclosing function as well as the file and line, because a header naming only a location leaves the reader to infer which formatter drifted. Its reach is deliberately partial and the docstring says so: only `format_*_label` is inspected, so a formatter renamed `_render_turn_row` passes unreported.

The **CSS clause** parses `_TUI_CSS_TEMPLATE` out of the module's AST and reports a non-zero `padding` on any selector outside `#left-pane` and `#right-pane`. A zero reset stays legal and expected, because `#rationale-content` must cancel the two cells Textual's `Markdown` ships, and the `__PANEL_INSET__` sentinel stays legal on the two panes.

Registration follows the project rather than the template's illustrative shape. The template shows one `repo` per structural check, while this repository keeps every check in the single `repo: local` block with `stages: [manual]`, so the new entry sits beside `check-bracketed-status-prefix`. CI gives each hook its own step, since `pre-commit run` accepts a single id per invocation, so the gate has its own `if: success() || failure()` step beside its sibling, and `PROJECT.md`'s `## Tooling` table carries the command. Both surfaces make it advisory: a `manual`-stage hook never fires during a commit and the quality job runs with `continue-on-error: true`, so the gate reports rather than blocks a merge.

The Red step ran the not-yet-registered id and observed ``No hook with id `check-reviewer-formatting` ``. The Green step then proved the gate has teeth before trusting it: a hermetic control in a system temp directory wrote one module carrying both defects and asserted three things from one run — exit 1, a header naming `format_x_label`, and a `#child` line, with no line mentioning `#rationale-content`. Both clauses fired and the zero reset stayed legal. The real `--all-files` run then reported `Passed`, so the eight delivered fixes leave `src/` clean, which is the arrival state an advisory ratchet requires and the reason this deliverable landed last rather than first.

Sourcing the function name was a fix, not a polish. The first control exited 1 with both violations but failed its own assertion `"format_x_label" in stdout`, because the label header named only file and line while the CSS clause named its selector. A structural check whose report makes the reader infer the offending symbol is exactly the friction these hooks exist to remove, so the AST walk now yields the enclosing function's name. No committed test script accompanies the hook: it is an Env deliverable, and the control was a one-off probe that left nothing behind.

### Verification audit
The suite is the gate and it is green: `3052 passed, 5 skipped` run with `pipefail`, so the pipeline reports pytest's own status rather than `tail`'s.

No production double survived. `format_cached_share` and `match_prompt_stem` each have exactly one definition — in `core/utils/money.py` and `core/utils/paths.py` — and every consumer imports them: the telemetry line, the panel's Session Cost row, `PromptManager`, `prompts`, and the persona route. That matters because the sandbox replica carried a local copy of the cached share, and the delivered adapter does not. The audit's one `placeholder` hit is prose: `section_sequence`'s docstring explains why an empty scope group's `(None)` leaf must not displace its header when the section list is read, and no stand-in row is constructed anywhere.

Consumers moved with the shapes they consume. `is_system_row` is read by routing alone (`textual_plan_reviewer_previews.open_context_node`), while `is_system_node` remains where classification is meant — `_is_context_data` and the `edit_details` gate — so the pair is a distinction rather than a duplicate. `read_detail_rows` serves the three migrated modules plus its own unit test, and no `_detail_map` definition survives.

The `edit_details` gate keeps the wide predicate and gives the persona leaf its own branch instead of swapping the predicate outright. That is a shape difference from the Case File's prescription and not a lost route: the branch names all three destinations, so `e` works on the System row and on the leaf beneath it. Swapping the predicate alone would have silenced the leaf, which is the route the bug asked to gain.

Suite hygiene found no redundant pair to prune. The four modules asserting panel rows drive four distinct surfaces — a plain list a formatter appended to, a mounted app after a persona switch, and the rendered pane at its root and at a category root — and the two separator assertions pin different `format_node_label` states.

The slice is `Ad-hoc (00)` with `Depends On: None`, so no milestone becomes complete and no box needs ticking. [Milestone 6](/docs/project/milestones/06-cross-cutting-consolidation.md) mentions this slice only as the measurement that added the third copy of the turn-metadata usage vocabulary, which cites it as the owner of that debt rather than as a deliverable slot. The two reviewer modules remain above the advisory 500-line ceiling and this slice extends both; that violation stays recorded in [Milestone 5](/docs/project/milestones/05-quality-gate-debt-reconciliation.md) rather than being resolved inside a bug-fix slice.

The stale-reference sweep is a judgement, not just a run. Retired shapes survive only in the Case File and the completed [04-05](/docs/project/slices/04-05-context-metadata.md) / [04-06](/docs/project/slices/04-06-context-actions.md) slices, whose problem statements narrate the pre-slice state by design; rewriting those would falsify the record rather than clear a stale reference. Every current architecture and component document describes the delivered shape.

## Verification
1. **Context root panel:**
   Run `teddy start` in a session that recorded token usage, open the plan reviewer, and park the cursor on `Context`.
   Confirm the panel shows a `Context` total, one `Model` row combining provider and name, and a `Session Cost` row ending in a cached-share suffix.
2. **Category root panel:**
   Park the cursor on `System`, then `Session`, `Turn`, and `History` in turn.
   Confirm each shows the `Context` total plus the four category rows and neither `Model` nor `Session Cost`.
3. **Persona leaf edit route:**
   Park the cursor on the persona leaf beneath `System` and press `e`.
   Confirm the editor opens `.teddy/sessions/<session>/<agent>.md` and no persona picker appears.
4. **History edit route:**
   Park the cursor on `History` and press `e`.
   Confirm the editor opens the reviewed turn's `input.md`.
5. **Action row separator:**
   Read any pending, running, or executed action row.
   Confirm the type and the summary are separated by an en dash.
6. **Shared gutter:**
   Compare a context file row against a rationale section row.
   Confirm their text starts in the same column.
