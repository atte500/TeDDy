# Slice: Record-Based Web Content Cache
- **Status:** In Progress
- **Milestone:** None (ad-hoc)
- **Depends On:** [Session-Scoped Content Cache for Every Remote Fetch](00-55-web-cache.md)
- **Specs:** None
- **Prototype:** [Case file: Tolerated Web Fetch Failure Prints a Full Traceback to the Console](../../debugging/05-web-fetch-traceback-console.md); proof in the [MRE](../../../spikes/debug/web-fetch-traceback-console/01-tolerated-fetch-traceback-mre.py) and its [replica](../../../spikes/debug/web-fetch-traceback-console/replica_web_content_service.py).
- **Component Docs:** [IWebContentCache](../../architecture/core/ports/outbound/web_content_cache.md), [WebContentService](../../architecture/core/services/web_content_service.md), [WebContentCacheAdapter](../../architecture/adapters/outbound/web_content_cache_adapter.md), [ContextService](../../architecture/core/services/context_service.md), [CachedWebContent](../../architecture/core/domain/cached_web_content.md)
- **Scope Slug:** `web-cache-records`

## Goal
Record every remote fetch outcome — body or failure — as one typed entry in the session cache, so an unreachable URL costs a single network attempt per session, the payload states why it is missing, and the operator console stays silent.

## Context
- `IWebContentCache` (`core/ports/outbound/web_content_cache.py`): a `runtime_checkable` protocol of `load_entries(session_root) -> dict[str, str]` and `merge_entries(session_root, Mapping[str, str]) -> None`. It has exactly three implementors: `WebContentCacheAdapter`, `tests/harness/setup/fake_web_content_cache.py`, and the inline `_ConformingCache` in `tests/suites/unit/core/ports/outbound/test_web_content_cache_contract.py`. Because the protocol is structural, `isinstance` accepts a record-shaped implementor even while the annotation says `str`, which is why the annotation and every implementor must move together.
- `WebContentService` (`core/services/web_content_service.py`): the port's sole consumer. `fetch_one` loads the map, fetches on a miss, merges the body, and caps the return at `read.max_lines`; `fetch_many` loads once, fetches misses concurrently through `_fetch_uncached`/`_fetch_verbatim`, and merges only non-`None` bodies. `_fetch_verbatim` already records a tolerated failure at `DEBUG` with the reason in the message and no `exc_info`, so the console is silent today.
- `ContextService` (`core/services/context_service.py`): the sole production consumer of `fetch_many`, calling it once in `get_context` and updating the `file_contents` body map. `_format_file_section` renders a `None` body as the fenced `--- FILE NOT FOUND ---` marker for both local paths and URLs, and that marker is asserted in `test_context_file_selection.py`, `test_web_content_cache_wiring.py`, `test_context_pdf_embedding.py` and `test_context_service.py`.
- `fetch_one`'s two consumers translate a raise generically: `ActionFactory` returns `Error: Failed to fetch URL (<e>)` and `textual_plan_reviewer_previews` catches `Exception` and notifies `Failed to fetch URL: <url>`. A typed `WebContentFetchError(TeddyError)` therefore reaches both messages with neither call site changed.
- `tests/harness/setup/fake_web_scraper.py`: `FakeWebScraper.calls` records every `(url, kwargs)` attempt, so "one attempt across two assemblies" is observable with the existing double.
- `docs/project/debugging/39-web-cache-persisted-failure-sentinel.md` (`Resolved`): rejected a failed fetch persisted as an empty string, because the reader could not distinguish that sentinel from a fetched empty body, and concluded "absence means 'not fetched yet', never 'fetch failed'". The same sentence sits in `ARCHITECTURE.md`'s Ubiquitous Language and Web Content Cache decision.
- `docs/project/debugging/05-web-fetch-traceback-console.md`: records the owner's decision in turns 22-23 that a tolerated fetch failure must print nothing, must state its reason in the payload, and must not be re-fetched within a session. This slice implements that ruling and therefore supersedes 39's conclusion while keeping its invariant: a stored value is never ambiguous about what it is.
- Ordering constraint: the seam widening deliberately spans the port, its three implementors and its sole consumer in one commit. A record-shaped protocol cannot be satisfied by a string-shaped implementor, and the consumer would read the wrong shape, so splitting it would break the suite at that commit. The outer contract in the same commit is unchanged (`fetch_one` still returns a body, `fetch_many` still returns the body map), which is what keeps every caller outside the seam untouched. This is why a caller-migration deliverable legitimately precedes the rendering deliverables.
- The end-to-end wiring tracer bullet already exists in `tests/suites/acceptance/test_web_content_cache_wiring.py` (established by slice `00-55-web-cache`) and is extended here rather than re-established.

## Scenarios
> As an operator, I want a failed remote fetch recorded once with its reason, so that the payload explains the gap and the session stops paying for the same dead URL.

```gherkin
Given a session whose turn context includes an unreachable URL
When the payload is assembled twice in that session
Then the scraper is asked for that URL exactly once
And the payload renders --- FETCH FAILED: <reason> --- for it
And nothing about the failure reaches the operator console
```

> As an agent, I want a READ on a URL that already failed this session to report the recorded reason, so that I do not retry a dead endpoint or mistake the gap for a missing local file.

```gherkin
Given a URL whose fetch already failed in this session
When a READ action resolves that URL
Then the action reports a failed fetch naming the reason
And the scraper is not asked again
```

```gherkin
Given a session whose context includes a reachable URL
When the payload is assembled
Then the body renders verbatim and is stored as a body record
And a later assembly in the same session fetches nothing
```

## Edge Cases
- **Empty exception message**: If the fetch failure's `str()` is empty (e.g. a bare `TimeoutError()`), then the recorded reason falls back to the exception type name, because a marker reading `--- FETCH FAILED:  ---` states nothing.
- **Multi-line exception message**: If the reason spans lines, then it is collapsed to a single line in the marker, because the marker is one line of a fenced block and must not silently grow into prose.
- **Both or neither outcome**: If a record is constructed with both a body and a failure reason, or with neither, then construction fails its contract assertion, because a record states exactly one outcome.
- **Body access on a failure**: If code asks a failure record for its body, then a contract assertion states the violation, because bug 39's invariant is that a failure can never masquerade as content.
- **Legacy cache file**: If a session cache holds plain-string values, then each reads as a body record, because an in-flight session must not lose its cache to an upgrade.
- **Damaged record**: If a stored value is neither a string nor a well-formed record, then the whole file reads as empty, matching the port's existing damage rule.
- **Local missing file**: If a local path is absent from disk, then `--- FILE NOT FOUND ---` still renders, because only a URL carries a fetch failure.
- **Absent session root**: If no session is in scope, then a failed URL is still retried on each assembly, because there is nowhere to record the outcome.
- **Tolerated cache write failure**: If persisting a failure record raises `WebContentCacheError`, then the reason still reaches the payload, because losing the rendered reason to a write failure is the worse outcome.
- **Duplicate URLs in one batch**: If the same failing URL appears twice, then it is attempted once and recorded once, because the batch de-duplicates before fetching.

## Key Unknowns
None. Every open question on this seam is settled by measurement or by an owner ruling: the cache shape, the consumer inventory, the marker's blast radius, and the attempt-counting surface were read from source in this session's discovery; the domain question — whether a failed fetch may be remembered — was decided by the owner (case file 05, turns 22-23) and is restated in the initial request. No runtime, rendering, or harness ambiguity remains, because every scenario is drivable through the existing `FakeWebScraper` and `FakeWebContentCache` with no new double and no network access.

## Impact
1. `[NEW]` `CachedWebContent` (`core/domain/models/cached_web_content.py`) — the typed record holding exactly one of a body or a failure reason, plus `WebContentFetchError(TeddyError)`, its raise surface.
2. `[EXTEND]` `IWebContentCache.load_entries` / `merge_entries` — value type widened from `str` to `CachedWebContent`, landed atomically with the adapter, the harness fake, the port-contract double and the coordinator, so the protocol is never satisfiable by only half its implementors.
3. `[MIGRATE]` `WebContentService.fetch_many` and `ContextService.get_context` / `_format_file_section` — the single production consumer moves from a body map to record projection and a reason-bearing marker. Surfaces producing or consuming the artifact, all migrated: session payload assembly (both `teddy start` and `teddy context` reach it through `IGetContextUseCase`), the `READ` action through `ActionFactory`, and the reviewer's URL preview. No surface is excluded.
4. `[PRUNE]` The string-shaped cache scripting surface on `FakeWebContentCache` once records land, and the "absence means 'not fetched yet', never 'fetch failed'" contract sentence in `ARCHITECTURE.md` (Ubiquitous Language and the Web Content Cache key decision) together with case file 39's matching conclusion, replaced by the record contract in this slice's Documentation phase.

## Deliverables
- [x] **Interface** - Add `CachedWebContent` (an `of_body` / `of_failure` record stating exactly one outcome) and `WebContentFetchError(TeddyError)`, exported from `core/domain/models`.
- [x] **Interface** - Widen `IWebContentCache` to records and move its sole consumer plus all three implementors onto them in one commit, while `fetch_one` still returns a body and `fetch_many` still returns the body map so nothing outside the seam changes.
- [x] **Migration** - Return records from `fetch_many` and project them in `ContextService`, rendering a failed record with today's marker so the payload stays byte-identical.
- [x] **Core** - Render `--- FETCH FAILED: <reason> ---` for a failed record, leaving the local-file marker and every non-URL path untouched.
- [x] **Core** - Merge every outcome into the session cache so a failed URL costs one attempt per session, and prove it with the MRE and the acceptance scenario.
- [x] **Core** - Raise `WebContentFetchError` from `fetch_one` for a cached failure so a READ reports the recorded reason without a new attempt.

## Implementation Notes

### Deliverable 1 — the typed fetch outcome record

Landed as `core/domain/models/cached_web_content.py` (`CachedWebContent`) plus `WebContentFetchError` in `core/domain/models/exceptions.py`, both re-exported from `core/domain/models` so the package root is the pinned public surface. Contract coverage is `tests/suites/unit/core/domain/models/test_cached_web_content.py` (12 cases).

Decisions this deliverable settled:

- **Guarded access, not bare fields.** The stored values are `_body` / `_failure_reason`; callers read `body` / `failure_reason`, each behind a contract assertion. That is what makes bug 39's invariant structural: asking a failure record for a body is an assertion failure rather than a `None` that flows into the payload and renders as missing content.
- **One outcome by identity, not truthiness.** The invariant compares against `None`, so an empty fetched body stays a body outcome while a blank failure reason is refused. Distinguishing "empty" from "absent" is precisely the ambiguity that killed the empty-string sentinel in slice `00-55-web-cache`.
- **Failure reasons are single-line by construction.** `of_failure` collapses internal line breaks and whitespace, because deliverable 4 renders the reason inside a one-line fenced marker and must never grow it into prose.
- **`WebContentFetchError` carries the URL beside its message.** Both existing translations (`ActionFactory` returning `Error: Failed to fetch URL (...)`, the reviewer preview notifying `Failed to fetch URL: <url>`) render the message unchanged, so deliverable 6 needs no call-site change.

Deferred on purpose: the empty-exception-message fallback to the exception type name belongs to deliverable 5, where the exception object is actually in hand; implementing it here would have been an untested guess.

Deliberately kept: `of_body`'s `assert body is not None` reads as defensive under a `str` annotation. It stays as a guard for untyped callers and is recorded as a candidate for the Verification hygiene audit rather than churned mid-deliverable.

## Verification
1. **One attempt per session:**
   Run `uv run python spikes/debug/web-fetch-traceback-console/01-tolerated-fetch-traceback-mre.py`.
   Verify the verdict block reports `console lines at INFO: 0`, `failure reason recorded at DEBUG: True`, `fetch attempts across two turns: 1`, and `PASS`.
2. **Reason in the payload and on disk:**
   Run `teddy start -m "inspect the failing resource" -c https://www.modulos.ai/mcp/` and let one turn complete.
   Open `.teddy/sessions/<name>/input.md` and confirm it contains `--- FETCH FAILED: ` followed by the HTTP status text for that URL, then open `.teddy/sessions/<name>/.web_cache.json` and confirm the URL maps to a `{"failure": ...}` object. Confirm the console printed no line about the failure.
3. **READ reports the recorded reason:**
   In the same session, ask the agent to read that URL.
   Confirm the execution report shows `Error: Failed to fetch URL` naming the recorded reason, and that no new fetch attempt appears.

### Deliverable 2 — the widened cache seam

Landed across the port, its three implementors and its sole consumer in one commit: `IWebContentCache` now declares `dict[str, CachedWebContent]` / `Mapping[str, CachedWebContent]`; `WebContentCacheAdapter` persists one single-key record per URL (`{"body": ...}` / `{"failure": ...}`); `FakeWebContentCache` scripts and records outcomes; and `WebContentService` wraps on write with `of_body` and unwraps on read with `.body`.

Decisions this deliverable settled:

- **The annotation is the enforced contract.** A `runtime_checkable` protocol accepts an object by attribute presence alone, so nothing at runtime noticed the value type moving from `str` to a record. `test_port_states_records_as_its_cache_value` reads the hints through `get_type_hints` and pins both, which is the only available runtime guard against a silent drift back to bare strings.
- **The on-disk form tolerates its own past.** A plain string value reads as a body, so a session that cached bodies before this upgrade keeps its cache instead of silently re-fetching everything.
- **Damage stays all-or-nothing.** `load_entries` delegates to `_read_parsed_cache` (absent, unreadable, or non-object file → `None`) and `_decode_entries` (any malformed entry → `None`), so one unreadable entry leaves no trustworthy map. A blank failure reason counts as malformed rather than reaching `of_failure`'s assertion, because the damage rule must not convert a corrupt cache into a crash. The two helpers were extracted during Integration after `ruff` flagged `PLR0911`; the suite count held at 2947 passed / 5 skipped across the split.
- **The outer contract never moved.** The coordinator unwraps cached bodies and wraps fresh ones, so `fetch_one` still returns `str` and `fetch_many` still returns `dict[str, Optional[str]]`. The proof is empirical rather than asserted: the Red step surfaced two `AttributeError`s in `cap_extracted_text` and `embed_in_fence` because the consumer briefly received a record, and both cleared without a single `ContextService` edit.
- **The fake refuses to coerce.** Two scripting sites outside the five migrated files still passed plain strings, and both failed loudly at `.body` — one disguised as `assert None is not None` because the preview handler converts a resolution failure into a notification. `FakeWebContentCache` deliberately does not accept `str` in place of a record: coercion here would have hidden the drift permanently instead of surfacing it at the global gate.

Deferred on purpose: `fetch_one` raising `WebContentFetchError` for a cached failure. Nothing writes a failure record until deliverable 5, so the only reachable branch is `.body`, whose assertion already refuses a failure record. Building that raise now would be an untested guess at a shape that does not yet exist.

### Deliverable 3 — the batch states outcomes, the payload still states bodies

`fetch_many` now returns `dict[str, CachedWebContent]`. A cache hit is handed back verbatim, a stored failure included, because the cache holds outcomes and the record *is* the outcome; a freshly successful fetch becomes `of_body`; a freshly failed fetch contributes no key at all. `ContextService` projects those records through a new `_project_outcomes` step onto the existing body map, so `file_contents` stays `Dict[str, Optional[str]]` and every renderer, token counter, and plan cap is untouched.

Decisions this deliverable settled:

- **The contract narrowed, and the docstring says so.** The old text promised "one entry per distinct URL". A record map has no way to state "this URL produced nothing", so a fresh failure contributes no key and the docstring now promises an entry per URL *that has an outcome*. That is safe rather than lossy because `_format_file_section` resolves through `.get()`, so an absent key and a `None` value reach the identical marker — the reason the payload is byte-identical despite the narrowed map. The test that claimed the old behaviour (`test_batch_maps_a_failed_url_to_none_and_merges_only_successes`) was renamed rather than retargeted, because its name asserted something the code no longer does.
- **One dict serves both the merge and the return.** The successful fetches are built once, merged, then added to the outcomes. Successes are the only thing worth persisting until deliverable 5 records failures, so merging and returning the same set is the whole rule. It stays inline rather than becoming a `_fetch_misses` helper: five lines, one caller, no distinct responsibility to name.
- **`_fetch_uncached` stays on `Optional[str]`.** The failure reason has no destination until deliverable 5 stores one, so widening it now would outrun the tests that pin it and invent a shape before anything consumes it.
- **The projection is a named step, not an inline comprehension.** `file_contents.update(<conditional comprehension>)` hides the rule in nesting. `_project_outcomes` states it once — a failure outcome contributes no body — and keeps every section renderer on the body map.
- **The `fetch_failures` map is deferred to deliverable 4.** Projecting a reason map now would leave untested dead plumbing, since no renderer reads it until the reason marker exists. The consequence is that deliverable 4 threads that map into **both** `_format_file_section` call sites rather than changing one branch, which is worth knowing before starting it.

**A live defect surfaced and closed.** `fetch_many` called `.body` on every cache hit, so a persisted `{"failure": ...}` record — already decodable by `WebContentCacheAdapter._decode_record` — aborted the entire payload on assembly. The Red step proved it through the real composition root rather than from source: `context_service.py:109` → `web_content_service.py:94` → `CachedWebContent.body`'s assertion, "a failed fetch outcome holds no body; check is_failure first". Two cases now pin it, one at the coordinator (`test_batch_returns_a_cached_failure_record_verbatim`) and one end to end through `IGetContextUseCase` (`test_a_cached_failure_renders_the_missing_marker_without_a_fetch`, asserting today's marker, no fetch, no merge, and that the reason has not yet reached the payload).

Count: full suite 2949 passed / 5 skipped — 2947 plus exactly the two added cases. No marker assertion changed anywhere.

### Deliverable 4 — the payload names the recorded reason

`_format_file_section` now prefers a recorded fetch reason over every other branch: reason → body → `--- FILE NOT FOUND ---`. Only a URL ever enters the reason map, so every local path keeps the missing-file marker, and the pre-existing assertions in `test_context_pdf_embedding.py` and `test_context_file_selection.py` stayed green without an edit.

Decisions this deliverable settled:

- **Two maps, never one widened value type.** `_project_outcomes` returns `(bodies, fetch_failures)`. A reason string living in the body map would be handed straight to `embed_in_fence` and render a rejected request as fetched page content — the ambiguity bug 39 rejected. Keeping them apart also leaves `file_contents` the shape deliverable 3 documented, so `_collect_items` and `_cap_plan_contents` were untouched: they read bodies and keep counting a `None` as `""`.
- **Marker precedence is the whole rule.** Reason first, body second, missing last. That single ordering is what "leaving the local-file marker and every non-URL path untouched" means concretely, and it needs no path-kind branch beyond the reason lookup itself.
- **`_format_content` carries a scoped `# noqa: PLR0913`.** The reason map is the sixth non-`self` parameter and `pyproject.toml` has no `max-args` override, so the bypass is inline with a stated reason rather than a file-wide exclusion — the same idiom `__init__` and `get_context` already use in this file.
- **`_format_session_history` got no reason map.** A session-history path is a plan or a report, never a URL.

**What the Red step protected.** Two cases failed on the absent marker with 34 passing around them. The survivors included `test_failed_fetch_renders_the_missing_marker_and_merges_nothing` and `test_get_context_handles_multiple_urls_with_parallel_fetch`, which both drive a *fresh* failure: it contributes no outcome key at all, so it still renders the missing marker. That behaviour changes in deliverable 5, not here. A third failing case would have meant the reason map leaked onto a non-URL path.

Count: full suite 2950 passed / 5 skipped — 2949 plus the single added unit case, because the acceptance case was renamed rather than added.

### Deliverable 5 — one attempt per session

`fetch_many` now merges whatever it fetched, with no success-only filter: `_fetch_verbatim` returns `of_body` on success and `of_failure(reason)` on the scraper's documented raise surface, `_fetch_uncached` carries records, and the merge therefore persists a failure exactly like a body. That single removed filter is the entire behaviour change — a dead URL costs one network attempt per session, `teddy resume` included, because the next `load_entries` finds the outcome.

Decisions this deliverable settled:

- **The failure is the cache's value, so it is stored.** A body-only cache forced a retry on every turn; recording the outcome moves the reason into the payload, which reaches both the operator and the model, while the console stays silent. This is why `ARCHITECTURE.md`'s "only successful fetches" invariant had to move, and why the change was partitioned across six deliverables instead of landing as a tweak.
- **The blank-reason fallback lives in the `except` block.** `str(exc).strip() or type(exc).__name__`, because `of_failure("")` trips its own contract assertion, and `str(exc)` exists only there — a `TimeoutError()` renders `--- FETCH FAILED: TimeoutError ---` rather than a marker naming nothing.
- **Absent session retries on purpose.** No session root means no cache, so each assembly re-attempts; the case states it so a later reader does not file it as a leak.
- **`ContextService` needed no edit.** Deliverable 4's two-map projection already renders a reason for any failure record handed to it, which is the evidence that splitting the projection was the right seam.

**The MRE restructure.** Three changes, each required for the proof to mean anything: its `_EmptyCache` discarded every merge, so `fetch attempts across two turns: 1` was unreachable whatever production did; the cache now persists outcomes in memory. Its turn order was INFO-then-DEBUG, so once failures were memoized the DEBUG turn became a cache hit and the reason verdict flipped for a reason unrelated to the fix; the DEBUG turn now comes first, and one attempt serves both verdicts. And the `replica` mode is gone: the replica returns `Optional[str]` bodies and could never satisfy an attempt-count verdict, so a documented mode guaranteed to fail was worse than no mode. The replica file stays on disk as the historical artifact case file 05 links.

Red → Green evidence: 7 failed / 47 passed across the three suites, with the MRE reporting `fetch attempts across two turns: 2`; then 54 passed, and the MRE reporting `console lines at INFO: 0`, `traceback rendered: False`, `failure reason recorded at DEBUG: True`, `fetch attempts across two turns: 1`, `PASS`.

Count: full suite 2953 passed / 5 skipped — 2950 plus the three added unit cases, since the batch case and the acceptance case were renamed and the fresh-failure URL case was retargeted.

### Deliverable 6 — a recorded failure states its reason

`fetch_one`'s cache-hit branch now checks `is_failure` and raises `WebContentFetchError(record.failure_reason, url=url)` before it touches `.body`. **The ordering is the fix**: `.body` on a failure record *is* a contract assertion, so reversing the two lines reinstates the developer-facing abort the Red step observed.

Decisions this deliverable settled:

- **No call site changed, and that is measured rather than assumed.** `ActionFactory`'s `WebReadAction.execute` catches `Exception` and returns `Error: Failed to fetch URL (<e>)`, so the recorded reason reaches the agent verbatim; the reviewer preview catches `Exception` and notifies `Failed to fetch URL: <resource>`, which names the resource only. The slice states neither call site changes, so the asymmetry is recorded here rather than silently "fixed" — the preview is a UI affordance, the action result is the model's input, and only the second needs the reason.
- **Only a *cached* failure gains the typed raise.** A fresh READ failure still propagates the scraper's own error unchanged, which is `fetch_one`'s documented raise surface and what `test_web_read_error_log_level.py` pins. Consequence worth stating: a fresh READ failure is not recorded, so a later READ retries it. That asymmetry between the batch path (records every outcome) and the single path (records only successes) is deliberate and out of this deliverable's scope.
- **A docstring now distinguishes both raise surfaces.** It documented only the propagated scraper error; it now names the typed raise for a recorded failure and the unchanged propagation for an unseen URL, because the method's contract genuinely has two now.

**What the Red step proved.** Two failures, neither an import error. The coordinator case aborted at `cached_web_content.py:51` with `a failed fetch outcome holds no body; check is_failure first`. The READ case failed on the diff `- Error: Failed to fetch URL (405 Client Error: Method Not Allowed)` versus `+ Error: Failed to fetch URL (a failed fetch outcome holds no body; check is_failure first)`, which showed the translation surface was already correct and only the coordinator's branch was wrong. Nineteen cases passed around them, `test_failed_fetch_propagates_and_merges_nothing` included, proving the fresh-failure surface needed no change.

Red → Green evidence: 2 failed / 19 passed; then 21 passed, and the full suite 2955 passed / 5 skipped. The count is 2953 plus the two cases the Red added — one inside `test_web_content_service.py`, one in the new `test_web_read_cached_failure.py` — which corrects an earlier note that miscounted the delta as one.
