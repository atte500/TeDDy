# Slice: Read Failure Tolerance and Cache Retry
- **Status:** In Progress
- **Milestone:** None (ad-hoc)
- **Depends On:** [allow-missing](allow-missing.md)
- **Specs:** [plan-format](../../specs/plan-format.md), [plan-format-validation](../../specs/plan-format-validation.md), [report-format](../../specs/report-format.md)
- **Prototype:** None
- **Component Docs:** [action_dispatcher](../../../architecture/core/services/action_dispatcher.md), [action_factory](../../../architecture/core/services/action_factory.md), [web_content_service](../../../architecture/core/services/web_content_service.md), [execution_orchestrator](../../../architecture/core/services/execution_orchestrator.md), [session_service](../../../architecture/core/services/session_service.md)
- **Scope Slug:** `read-tolerance`

## Goal
A `READ` that cannot deliver its resource reports the failure honestly, and a plan author who marked it optional keeps the run going. The recorded reason survives into the next turn's payload, and an explicit re-READ of a recorded failure makes one fresh attempt so a transient failure can heal.

## Context
- `ActionFactory._create_web_read_action`: wraps the coordinator's fetch in `try/except` and returns the string `Error: Failed to fetch URL (<reason>)`. `ActionDispatcher._execute_and_process_result` wraps a READ string result as `{"content": ...}` under `ActionStatus.SUCCESS`, so a failed fetch is currently reported as a success carrying an error sentence.
- `ActionDispatcher._execute_and_process_result`: assigns `FAILURE` only for a dict result carrying a non-zero `return_code` (an EXECUTE result) or when the handler raises. `_tolerated_absent_target` short-circuits an absent local READ/MOVE/DELETE target to `SKIPPED` under `allow_missing` and explicitly excludes URLs. `_prepare_execution_params` pops `allow_missing` so it never reaches the adapter call.
- `ExecutionOrchestrator._handle_action_in_loop`: halts on any `FAILURE` whose params lack `allow_failure`, and reports the skipped remainder with a hint naming EXECUTE. The check is already generic over the key, so it starts working for a READ the moment the parser extracts the flag.
- `ActionParserStrategies`: `parse_resource_action`, `parse_move_action`, and `parse_delete_action` map `Allow Missing` through `text_key_map` plus `coerce_action_params`. `Allow Failure` is extracted only by the EXECUTE strategy in `action_parser_complex`, so a `Allow Failure` written on READ/MOVE/DELETE is silently discarded today.
- `ValidationRules` (`filesystem.py`, three sites): waive the existence check when `allow_missing` is set — READ resource, MOVE source, DELETE path. The hard guards (MOVE destination exists, non-empty directory delete) stay hard.
- `SessionService._apply_single_log_effect`: admits a READ's resource path to turn context only on `SUCCESS`; `SKIPPED` and `PENDING` contribute nothing; `FAILURE` contributes only for `EDIT`.
- `WebContentService.fetch_one`: raises `WebContentFetchError` when the session map holds a failure record, without any new attempt. `fetch_many` serves a recorded failure verbatim. `_serves_no_content` (a blank body reads as a miss) is shared by both.
- `IWebContentCache` / `WebContentCacheAdapter`: one outcome per URL — `{"body": ...}` or `{"failure": ...}` — merged atomically, with no TTL.
- `ContextService._format_file_section`: renders `--- FETCH FAILED: <reason> ---` from a failure record, so the reason reaches `input.md` whenever the URL stays in the turn's scope.
- `ExecutionReport`: `ActionStatus` carries `SUCCESS`, `FAILURE`, `SKIPPED`, `PENDING`, `INTERRUPTED`; `ExecutionReportAssembler` returns `RunStatus.FAILURE` whenever any log failed, so a tolerated failure still paints the turn red, exactly as `EXECUTE` `Allow Failure` does.

## Scenarios

> As a plan author, I want to mark a `READ` as optional so that an unreachable page does not halt the rest of my plan.

```gherkin
Given a plan whose first action is a READ of an unreachable URL with no Allow Failure flag
When the plan executes
Then the READ reports FAILURE and its details state the fetch reason
And every remaining action reports SKIPPED naming the failed READ
And the turn's run status is FAILURE
```

> As a plan author, I want the rest of the plan to run when I declared the resource optional.

```gherkin
Given a plan whose first action is a READ of an unreachable URL with Allow Failure: true
And a following action that writes a file
When the plan executes
Then the READ reports FAILURE and its details state the fetch reason
And the following action executes instead of being skipped
And the turn's run status is FAILURE
```

> As an agent on the next turn, I want to know why the resource was unavailable.

```gherkin
Given a turn whose READ of an unreachable URL reported FAILURE under Allow Failure
When the next turn's payload is assembled
Then input.md renders that URL's section with --- FETCH FAILED: <reason> ---
And no new network attempt was made for that URL
```

> As an agent retrying a page that was down earlier, I want my explicit READ to try again.

```gherkin
Given the session recorded a URL as unfetchable on an earlier turn
When a later plan explicitly READs that URL
Then the coordinator makes exactly one fresh attempt
And a successful attempt replaces the recorded failure with the fetched body
And a failed attempt records the new reason and raises it
```

> As an operator, I want a tolerant local target absence to stay a skip.

```gherkin
Given a plan whose READ target is a local path that does not exist with Allow Missing: true
When the plan executes
Then the READ reports SKIPPED naming the missing path
And the following action executes
```

## Edge Cases
- **Blank extraction under a retry**: A page that yields no extractable text is recorded as a failure with the reason "the page yielded no extractable text", so `fetch_one` retries it like any other recorded failure, because the page may extract correctly now.
- **Both flags on one local READ**: An absent target still short-circuits to `SKIPPED` before dispatch; a present-but-unreadable target (corrupt PDF, animated GIF) reports `FAILURE` and the plan continues.
- **`Allow Missing` on a URL**: It stays a no-op, because a URL is never existence-checked; only `Allow Failure` tolerates a fetch failure.
- **Retry ceiling**: `fetch_one` makes exactly one fresh attempt per call — no loop, no backoff. A second consecutive failure records the new reason, so the marker never shows a stale cause.
- **No session root**: Nothing is cached, so every `fetch_one` was already a fresh attempt and the retry changes nothing observable.
- **Cache write failure during a retry**: The existing tolerance holds — the failure is logged and the fresh outcome is still returned or raised.
- **Turn-context admission for a URL**: A failed READ's resource must enter turn context exactly as a successful one does today; the local-path validity gate must not reject a URL.
- **`Allow Failure` on MOVE/DELETE**: A runtime failure (permission denied, non-empty directory) reports `FAILURE` and the plan continues; the hard pre-flight guards are unchanged.
- **`Allow Failure` on CREATE/EDIT**: It stays unparsed and therefore ignored, unchanged from today, because those verbs are outside this slice.
- **Report of a failed READ**: The reason must be visible in that turn's report. The template's `Error: Failed to fetch URL` classification branch is dead once the swallow is gone and must be pruned either way.
- **Tolerated failure and run status**: One tolerated failure still yields `RunStatus.FAILURE`, matching `EXECUTE` `Allow Failure` today; softening the rollup is out of scope.

## Key Unknowns
- [x] [Domain] One merged tolerance flag versus two: The user chose two flags, so each name states one fact — `Allow Missing` for an absent target, `Allow Failure` for a runtime failure.
- [x] [Domain] Status of an attempted-but-failed `READ`: `FAILURE`. `SKIPPED` is reserved for "nothing to attempt" and would also drop the URL from turn context, losing the reason.
- [x] [Domain] Default continuation on a failed `READ`: halt, because a plan that depended on that resource should re-plan.
- [x] [Technical] Whether the session cache can retry a recorded failure without disturbing turn-to-turn assembly: Yes, by scoping the retry to `fetch_one` and leaving `fetch_many` untouched.
- [x] [Harness] How the suite drives a fetch failure deterministically: The existing `FakeWebContentCache` and the scraper double already serve recorded failures and raise fetch errors, so no new harness primitive is needed beyond the plan builder gaining the flag.

## Impact
1. `[EXTEND]` `ActionParserStrategies.parse_resource_action` / `parse_move_action` / `parse_delete_action` — extract `Allow Failure` into `allow_failure` with bool coercion, alongside the existing `Allow Missing`.
2. `[EXTEND]` `ActionDispatcher._prepare_execution_params` — also pop `allow_failure` so it never reaches an adapter call, mirroring the existing `allow_missing` pop.
3. `[MIGRATE]` `ActionFactory._create_web_read_action` — drop the `try/except` so a fetch error propagates and the dispatcher records `FAILURE` with the reason, instead of returning a success-shaped error string.
4. `[EXTEND]` `WebContentService.fetch_one` — treat a recorded failure as a miss so it makes one fresh attempt and re-records the outcome; `fetch_many` and `_serves_no_content` keep their current behavior.
5. `[EXTEND]` `SessionService._apply_single_log_effect` — admit a READ's resource path on `FAILURE` as well as `SUCCESS`, so the URL survives into the next payload.
6. `[MIGRATE]` `execution_report.md.j2` — prune the now-dead `Error: Failed to fetch URL` classification branch; a failed READ's reason already renders as its **Details:** line.
7. `[MIGRATE]` `ExecutionOrchestrator` skip hint — drop the EXECUTE-only wording, since the flag now applies to four verbs.
8. `[MIGRATE]` Teaching surfaces — `plan-format.md`, `plan-format-validation.md`, `report-format.md`, `resources/MRP.md`, and the agent prompt resources that describe `Allow Missing`.

## Deliverables
- [x] **Harness** - Extend the plan builder driver to emit `Allow Failure` on READ/MOVE/DELETE and confirm the cache/scraper doubles can drive a recorded failure and a fresh failure.
- [x] **Core** - Parser extracts `Allow Failure` for READ/MOVE/DELETE; the dispatcher pops it; a URL READ's fetch error surfaces as `FAILURE` carrying the reason; the halt check honors either flag and the skip hint names all tolerated verbs.
- [x] **Core** - `fetch_one` retries a recorded failure exactly once and re-records the outcome, while `fetch_many` continues to serve recorded failures with no network attempt.
- [x] **Core** - A failed READ's resource enters turn context so the next payload renders the `--- FETCH FAILED: ---` marker.
- [x] **Adapter** - The report template no longer carries the dead `Error: Failed to fetch URL` branch; a failed READ's reason already renders as its **Details:** line.
- [x] **Migration** - Update the two plan-format specs, `report-format.md`, `MRP.md`, the agent prompt resources, and the five component docs to describe both flags and the honest failure status.

## Implementation Notes
- **Report rendering needs no new branch.** `render_action_summary` renders a non-mapping `details` as a `- **Details:**` bullet carrying the raw value, and the dispatcher records a raised handler error as a plain string in `details`. So once `WebReadAction` stops swallowing, a failed READ's reason appears on its **Details:** line for free; the only template change is pruning the now-dead `Error: Failed to fetch URL` classification branch.
- **A URL survives the context gate.** `_apply_single_log_effect` extracts the resource via `normalize_resource_path` (which returns a bare URL or a link's target unchanged) and admits it through `is_valid_path`, whose guard lets any `http:`/`https:` string through. Relaxing READ admission from `SUCCESS`-only to also allow `FAILURE` is therefore sufficient; the URL then reaches the next payload and renders its `--- FETCH FAILED: ---` marker.
- **The two flags stay separate.** `Allow Missing` keeps its name and meaning. It is not renamed, merged, or overloaded, because each flag states one fact and they compose.
- **Retry belongs to the single read.** `_serves_no_content` is shared by both operations, so branching on a recorded failure inside `fetch_one` (rather than inside that helper) is what keeps assembly from re-fetching dead URLs.

### Deliverable 1 — Harness notes

- `MarkdownPlanBuilder.add_read`/`add_move`/`add_delete` gained an optional `allow_failure` parameter, rendered through the same `_render_flag` helper `allow_missing` already uses. A caller-supplied string such as `"TRUE"` reaches the parser verbatim, while a bool renders lowercased, so the capitalisation test asserts exactly what the parser sees.
- The six near-identical `if <flag> is not None: params[...] = self._render_flag(...)` blocks across the three verbs were consolidated into one `_set_flag(params, key, value)` helper. The rendered bullets and their insertion order are unchanged, proven by the builder, allow-missing parser, and parser-metadata suites staying green (40 passed).
- No new harness primitive was needed for the doubles. `FakeWebContentCache(entries={url: CachedWebContent.of_failure(...)})` drives a recorded failure and `FakeWebScraper(failures={url: exc})` drives a fresh failure; both are already exercised by `test_web_content_service.py`, matching this slice's checked Harness Key Unknown.
- Coverage lives in `tests/suites/unit/test_plan_builder.py::test_builder_renders_allow_failure_for_tolerated_verbs`, parametrized over the three verbs and both the bool and raw-string flag spellings.

### Deliverable 2 — Core notes

- **The parser mirrors `Allow Missing`.** Each verb strategy (`parse_resource_action`, `parse_move_action`, `parse_delete_action`) gained `"Allow Failure": "allow_failure"` in its `text_key_map` plus `"allow_failure": bool` coercion, so the flag arrives as a real boolean and any capitalisation of `true` reads as `True`. The absent-flag guard proves no key is produced when the bullet is missing.
- **The dispatcher strips the flag.** `_prepare_execution_params` now pops `allow_failure` alongside `allow_missing`, because the filesystem adapter methods declare only named parameters and would raise on a leaked keyword.
- **A URL READ fails honestly.** `ActionFactory._create_web_read_action` no longer wraps the fetch in a `try/except` that returned a success-shaped `Error: Failed to fetch URL (...)` string. `WebContentFetchError` now propagates to `ActionDispatcher`, which records `FAILURE` with `str(e)` as its details, so the reason renders on the report's **Details:** line for free. The now-unused `import logging` was removed.
- **`WebReadAction` is stateless.** The wrapper lost its stored `fetcher` and its obsolete "monkeypatching" comment, becoming a closure-capturing handler; `WebContentFetchError`'s docstring was corrected to describe surfacing the reason directly instead of the removed factory translation.
- **The halt check needed no edit.** It already reads `action.params.get("allow_failure")` generically, so a READ failure halts by default and continues under the flag exactly as EXECUTE does. The skip hint was reworded to name all four tolerated verbs, and both behaviors are now proven by dedicated orchestrator tests.
- **Two tests migrated, one deleted.** `test_action_factory_web_read_error_handling.py` and `test_web_read_cached_failure.py` now expect a raised `WebContentFetchError` instead of a returned error string. `test_web_read_error_log_level.py` was deleted because it asserted the removed factory DEBUG log; DEBUG-not-WARNING coverage already lives in the coordinator's `test_batch_records_the_failure_reason_at_debug`.
- **New coverage.** `test_parser_allow_failure.py` (flag extraction on all three verbs + capitalisation), `test_action_dispatcher_allow_failure.py` (flag stripped before the adapter), `test_read_failure_status.py` (honest `FAILURE` carrying the reason), and READ halt-by-default plus continue-under-flag cases in `test_execution_orchestrator.py`.
- **No retry yet.** `fetch_one` still raises on a recorded failure without a fresh attempt; scoping that retry to `fetch_one` (leaving `fetch_many` and `_serves_no_content` untouched) is Deliverable 3.

### Deliverable 3 — Core notes

- **The retry is scoped to the single read.** `fetch_one`'s miss condition became `record is None or record.is_failure or self._serves_no_content(record)`. `record.is_failure` short-circuits before `_serves_no_content` is evaluated, so a failure record's `.body` assertion (which aborts when unwrapped) is never tripped. `_serves_no_content` and `fetch_many` logic are untouched, so assembly still serves a recorded failure verbatim with no network attempt.
- **One fresh attempt per call, no loop.** `_resolve_fresh` is called once; a second consecutive failure re-records the new reason through `_merge_entries` and raises it, so the `--- FETCH FAILED: ---` marker never shows a stale cause.
- **A blank stored body retries like a failure.** `_serves_no_content` still classifies a blank body as a miss for both surfaces, so a persistently blank page re-records "the page yielded no extractable text" on each single read.
- **Docstrings refreshed.** `fetch_one` now describes the retry and the "no attempt for assembly" split; `_serves_no_content` states only its classification, leaving the retry decision to the fetch surfaces.
- **Coverage.** `test_a_cached_failure_is_retried_once_and_heals` and `test_a_cached_failure_retry_records_the_new_reason_when_it_fails_again` (the two branches of the retry scenario), `test_a_persistently_blank_page_is_retried_on_each_single_read` (the blank-under-retry edge case), and the flipped factory-level `test_a_read_on_a_recorded_failure_retries_once_and_heals`. Batch invariants stay green through the unchanged `test_batch_costs_one_attempt_per_session_for_a_failed_url` and `test_batch_returns_a_cached_failure_record_verbatim`.

### Deliverable 4 — Core notes

- **The admission rule is URL-scoped, not READ-wide.** The first Green relaxed the FAILURE gate to admit *any* failed READ, and the full suite caught the over-reach: `test_transition_to_next_turn_prevents_context_leakage_on_failure` asserts a failed local `failed.py` never leaks into context. Re-admitting a failed local path is pure pollution — a corrupt PDF or binary would only fail again at assembly (local reads are not cached) and its reason already lives in the always-carried `report.md`. So the rule admits a failed READ's resource only when it is a remote `http:`/`https:` URL, where the session cache holds the failure and the payload renders `--- FETCH FAILED: <reason> ---` at no network cost.
- **`_apply_single_log_effect` extracts the resource before the status check** and delegates the failed-action decision to `_admits_failed_target(action_type, path)`: a failed EDIT target is admitted so the next plan can re-apply the change, a failed READ resource is admitted only for a remote URL, and a failed CREATE contributes nothing (no file was written to inspect). The SKIPPED/PENDING guard and the `lines` line-range guard stay intact and separate, so a partial view never names the whole resource.
- **The URL gate is real and now pinned.** `SessionRepository.is_valid_path` already let a URL through via its `":" in path_str and not path_str.startswith(("http:", "https:"))` guard, but no test covered it. `test_is_valid_path_accepts_a_url` (parametrized over http/https with query and fragment) and `test_is_valid_path_rejects_a_local_path_with_a_colon` now lock that gate, so the failed-READ admission cannot be silently dropped by a later change.
- **Coverage.** `test_path_added_when_read_fails_at_runtime` (a failed URL READ enters the set), `test_path_not_added_for_failed_local_read` (a failed local read stays out), and `test_path_not_added_for_failed_line_scoped_url_read` (the line-range guard wins even for a URL) in `test_execution_failure_context.py`. The full suite is green at 3419 passed, 5 skipped, with the pre-existing leak-prevention guard passing unchanged.

### Deliverable 5 — Adapter notes

- **The sentinel branch was dead, not merely redundant.** In `execution_report.md.j2` the content-classification loop is gated on `log.details is mapping and log.details.get('content')`, and it computed `is_failed_url_read = is_url_read and content_text.startswith('Error: Failed to fetch URL')`. After Deliverable 2 a real failed URL READ is `FAILURE` with `str(e)` as a plain-string `details`, so it never enters the mapping gate at all — `read_target`, `is_url_read`, `content_text`, and `is_failed_url_read` were unreachable in production. The prune collapsed the chain to `is_failure or (is_read and is_success and not is_line_scoped_read)`; `is_read`, `is_success`, `is_failure`, and `is_line_scoped_read` all stay.
- **The stale tests modeled the removed shape.** The two `test_url_read_failure_renders_status_only_*` tests built a `SUCCESS` log whose `details={"content": URL_ERROR}` — a shape the factory no longer produces. They were reconciled to the real contract: `test_failed_url_read_renders_reason_without_dumping_content_{session,execute}_mode` build a `FAILURE` log with a plain-string reason and assert the reason renders as the entry's **Details:** line while no content is dumped and no note appears. Those pass on the old template because a string `details` skips the mapping loop; they document the true contract but were not the Red.
- **The genuine Red pinned the prune's value.** `test_url_read_body_starting_with_legacy_error_sentinel_still_renders` asserts that a *successful* URL READ whose extracted body happens to begin with the literal `Error: Failed to fetch URL` still renders under `## Resource Contents`. On the old template the dead sentinel branch silently dropped that body (`assert 0 == 1`); after the prune it renders. That is the single Red the Green flipped.
- **No behavior changed for any real surface.** A failed READ's reason still renders as its **Details:** line (a string `details`); a successful URL READ still dumps in execute mode and suppresses in session mode; local full and line-scoped reads are unchanged, including the intentional "Up-to-date contents" note. Placement suite 18 passed; full `make test` green at 3420 passed, 5 skipped.

### Deliverable 6 — Migration notes

- **The plan specs taught one flag each verb lacked.** `plan-format.md`'s READ section gained an `Allow Failure` bullet (a runtime fetch failure is tolerated and the following actions still run; without the flag a failed READ halts) plus a `Failure Status` bullet (a READ that cannot deliver reports `FAILURE`, never a success carrying an error sentence, with the reason on its details and a failed remote resource staying in turn context for the `--- FETCH FAILED: ---` marker). MOVE and DELETE each gained an `Allow Failure` bullet beside their existing `Allow Missing`. The two flags stay separate because each states one fact.
- **The validation/runtime split is now explicit.** `plan-format-validation.md` gained a note under Action-Specific Logical Checks that `Allow Failure` is a runtime tolerance honored at execution and appears in no pre-flight rule, while `Allow Missing` tolerates an absent target and is validated where noted. `plan_validator.md` was read and left unchanged: `Allow Failure` gates runtime continuation, not any existence or structure check.
- **The report spec stopped naming EXECUTE alone.** `report-format.md`'s sequential-halt hint now reads "use 'Allow Failure: true' in EXECUTE, READ, MOVE, or DELETE actions to continue", matching the orchestrator's emitted string, and the Action Log bullet states a failed READ's fetch reason renders on its **Details:** line and is never dumped as page content.
- **`MRP.md` and the five impacted component docs carry the flag and the retry.** `MRP.md` gained `Allow Failure` bullets on READ/MOVE/DELETE; `action_dispatcher.md` names `allow_failure` in the strip list and states `never_raises` records the raised reason as details; `action_factory.md` gained `fetch_failure_propagates`; `execution_orchestrator.md`'s `halt_on_failure` names all four verbs; `session_service.md` gained `failed_action_context_admission` (a failed remote-URL READ is admitted, a failed local read is not); `web_content_service.md`'s `fetch_one` postconditions/exceptions and its two invariants were rewritten to the retry-once split, and the removed `Failed to fetch URL` translation was dropped.
- **No agent prompt resource taught the flags.** The turn-52 flag-mention `git grep` listed no `.teddy/prompts/*.md` file, so the "agent prompt resources" clause is satisfied by `MRP.md` alone, and it did not list `action_parser_strategies.md` either, so the parser-side mirror of the flag needed no doc edit.
- **Docs-only change; suite stayed green.** All five impacted component docs already read `Status: Implemented`, so the As-Built step was a content confirmation, not a status flip. Turning the full `make test` after the doc edits stayed at 3420 passed, 5 skipped, proving the specs, `MRP.md`, and component-doc rewrites broke no prompt, script, or validation test.
- **The stale-reference check cleared its one live hit.** A repo-wide `git grep` for the pruned `Failed to fetch URL` sentinel returned one live match, `textual_plan_reviewer_previews._resolve_read_resource`. It is legitimate: the reviewer calls `WebContentService.fetch_one` inside a `try` and notifies `Failed to fetch URL: {resource}` in its `except` block, so it consumes the raised exception rather than branching on a success-shaped error string — preview-object behavior this slice does not touch. The other matches are history (debugging and older slice docs) or intentional fixture data (`test_report_read_render_placement.py` feeds the literal as a *successful* body to prove the prune keeps a real body), so no stale reference remains.

## Verification
1. **A failed READ halts by default:**
   Create a plan file with a `### \`READ\`` action targeting `https://example.invalid/` (a host that cannot resolve) and a following `EXECUTE`.
   Run `uv run teddy execute <plan_file>`.
   Confirm the console prints `READ` then `FAILURE`, the following action prints `SKIPPED` with the halt hint, and the report's Overall Status is `FAILURE`.
2. **Allow Failure keeps the plan going:**
   Add `- **Allow Failure:** true` to the same READ.
   Run `uv run teddy execute <plan_file>` again.
   Confirm the following action prints its own status line instead of `SKIPPED`, and the report still shows the READ as `FAILURE` with the fetch reason in its details.
3. **The reason reaches the next turn:**
   Run `uv run teddy start`, submit the tolerant plan above, then inspect the turn directory that follows it under `.teddy/sessions/<name>/`.
   Confirm `input.md` contains `--- FETCH FAILED: ` followed by the failure reason for that URL.
4. **An explicit re-READ heals:**
   With `http://127.0.0.1:8000/page` unreachable, submit a turn that READs it with `Allow Failure: true`, and confirm `.teddy/sessions/<name>/.web_cache.json` stores a `{"failure": ...}` record for it.
   Start `python -m http.server 8000` in a directory containing a `page` file, submit a turn that READs the same URL, and confirm the READ reports `SUCCESS` and the cache record for that URL is now `{"body": ...}`.
5. **Turn assembly does not retry:**
   Stop the local server, submit a turn whose context includes the now-dead URL without an explicit READ, and confirm `input.md` renders the `--- FETCH FAILED: ---` marker while the console shows no new fetch attempt for it.
