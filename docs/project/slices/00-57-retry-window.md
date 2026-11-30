# Slice: Monotonic Retry Window over Transient Failures Only
- **Status:** Planned
- **Milestone:** None (ad-hoc)
- **Depends On:** None
- **Specs:** None
- **Prototype:** Required before the Core deliverable — the `[Technical]` unknown below needs one request-count probe in `spikes/`.
- **Component Docs:** [LiteLLMAdapter](/docs/architecture/adapters/outbound/litellm_adapter.md), [ILlmClient](/docs/architecture/core/ports/outbound/llm_client.md), [InterruptGuard](/docs/architecture/core/utils/interrupt_guard.md)
- **Scope Slug:** `retry-window`

## Goal
A run that wakes from idle sleep survives the dead socket and completes on its own, because the completion retry is bounded by a 30 s window of elapsed monotonic time over transient failures only, while the `llm:` block stays pure pass-through.

## Context
- The failure: idle sleep freezes the process holding a live socket. On wake the socket is dead, the first completion attempt fails, and nothing above the model call catches that error, so the run prints `Error: …` and exits 1. Screen lock is not involved, because a lock delivers no signal and stops nothing.
- `LiteLLMAdapter.get_completion`: reads the attempt ceiling with `final_params.get("max_retries")` (`litellm_adapter.py:149`), defaults to `3` (`:150`), and loops `range(max_attempts)` (`:153`).
- `LiteLLMAdapter._should_retry_completion` (`:245-266`): fast-fails auth through `_is_auth_error`, which matches a `_AUTH_ERROR_HINTS` substring **or** an `isinstance` against `litellm.AuthenticationError`; every other exception retries with `delay = 0.5 * (2**attempt)` (`:258`) slept through the injected `ITimeService` (`:259-264`). Three attempts therefore span roughly 1.5 s of backoff regardless of what failed.
- The mismatch in one sentence: the budget is counted in attempts while the damage is measured in time until the network returns. Immediately after wake the socket errors in milliseconds, so all three attempts burn out while the interface is still reassociating.
- Over-broad classification: every non-auth failure retries, so a `ContextWindowExceededError` — a 400 that can never succeed — sends three identical oversized requests and pays for all three. That contradicts the Transient Resilience law, which permits retrying only known transient modes (SSL, Timeout, 5xx).
- Measured taxonomy: `litellm`'s hierarchy carries status codes where they matter (`AuthenticationError` 401, `PermissionDeniedError` 403, `NotFoundError` 404, `BadRequestError` 400, `ContextWindowExceededError` 400, `UnprocessableEntityError` 422, `RateLimitError` 429) and leaves the connection classes status-less (`APIConnectionError`, `Timeout`, `ServiceUnavailableError`, `InternalServerError`, `BadGatewayError`). `exception_mapping_utils.py` translates every SDK error into those types, so one allow-list covers all providers.
- Transport and policy are different families: `BudgetExceededError`, `BlockedPiiEntityError`, and the guardrail exceptions derive from bare `Exception` rather than `APIError`, so retrying them repeats a policy violation and spends more budget. The predicate therefore also reads `getattr(error, "status_code", None)`, so a future class carrying a code classifies without a code change.
- litellm's own precedent is an allow-list, not a deny-list: `_should_retry(status_code)` retries 408, 409, 429, and any `>= 500`, and refuses every other 4xx.
- A second retry owner is unproven rather than assumed: `max_retries` is read with `.get()` and left in `final_params`, so it reaches `litellm.completion`, which reads it into `optional_params` (`litellm/main.py:1266`, `:1701`), and `openai.DEFAULT_MAX_RETRIES` is `2` on openai 2.30.0. Whether that produces a second retry loop inside each of our attempts is the open `[Technical]` unknown below, so `llm:` is forwarded unchanged either way.
- Clock semantics decide the design: a monotonic clock does not advance while the machine sleeps (macOS `mach_absolute_time`, Linux `CLOCK_MONOTONIC`), whereas wall clock does. A monotonic window therefore measures awake retrying time and survives the suspend intact; a wall-clock window would be consumed by the sleep itself and leave zero recovery budget on wake.
- No monotonic clock on the injected port: `ITimeService` exposes `now`, `now_utc`, and `sleep` only. `InterruptGuard(monotonic: Callable[[], float])` is the established precedent for a raw injected clock, wired as `time.monotonic` at `container.py:255-257`, and its own docstring states the injection exists so tests advance time deterministically without sleeping.
- Retry sleeps do not block the main thread: `PlanningService` calls the adapter from inside `run_interruptible`, which polls every `_POLL_SECONDS = 0.05`, so a long window stays interruptible with `q` or Ctrl+C.
- `PlanningService._perform_generation_with_retry` (`:209-259`) reads the same `llm.max_retries` key (`:218-219`) for its empty-content loop (`:231`) and has no `except`, so an adapter failure propagates unchanged. That loop is a different concern and stays untouched.
- The `llm:` block is pure pass-through, documented twice (`config.yaml`: "all keys under `llm` pass directly to litellm"; `README.md`: "All `llm.*` settings pass directly through to LiteLLM"). `_prepare_completion_params` merges it wholesale, so this slice adds no key to it and removes no key from it.
- `final_params` is built once before the loop (`:145`) with `timeout: 300` already merged, so a hanging attempt costs up to five minutes whatever the retry window is; `llm.timeout` is the user-facing knob for that shape.
- A hardcoded window is legal here: `ARCHITECTURE.md` documents a product-decision exception for exactly this family — `InterruptGuard.GRACE_WINDOW_SECONDS`, `ShellAdapter._POLL_INTERVAL_SECONDS`, `interruptible_call._POLL_SECONDS`, and the waiting indicator's frame constants. The slice extends that sentence, or the new constant is an undocumented violation of the Centralized Configuration law.
- Existing pins that must survive or be deliberately rewritten: `test_litellm_adapter_retries.py` pins the three-call backoff `[0.5, 1.0]`, the exhaustion `LlmApiError`, the auth fast-fail, and the timeout retry; `test_litellm_retries.py` pins the SSL case with `[0.5, 1.0]`.
- Double-billing is possible and bounded: if the provider finished generating but the reply never arrived, a retry pays for that turn twice. The window bounds how often that can happen.

## Scenarios

> As a user who walked away and let the machine sleep, I want the run to recover when I come back so that I do not have to notice, re-read, and re-plan a dead turn.

```gherkin
Given a turn whose first completion attempt fails with a connection error right after the machine wakes
And the network returns a few seconds later
When the adapter retries within the configured window
Then the turn completes and no error is printed
And the elapsed monotonic time spent retrying never exceeds the window
```

> As a user whose endpoint is genuinely broken, I want a bounded wait instead of an unbounded one.

```gherkin
Given a transient failure that never stops
When the retry window is exhausted
Then the adapter raises the LLM error naming how many attempts it made and the window it used
And the run fails once rather than retrying forever
```

> As a user who mistyped a model name, I want the failure immediately.

```gherkin
Given a completion rejected as a permanent client error
When the adapter classifies it
Then exactly one request is made with no backoff sleep
And the error surfaces at once
```

> As a project maintainer, I want the documented `llm:` pass-through contract to survive the change.

```gherkin
Given a project that sets `llm.max_retries`, `llm.timeout`, or any other `llm` key
When the adapter issues a completion
Then the `llm` block reaches litellm unchanged, with no Teddy key added or removed
And the adapter's own retry bound is independent of those values
```

## Edge Cases
- **Suspend during the window:** If the machine sleeps mid-window, then the monotonic elapsed value stays where it was, because the monotonic clock does not advance during sleep; a wall-clock deadline would have expired and is therefore rejected as the clock.
- **Window already spent:** If a transient failure arrives when the elapsed time already exceeds the window, then exactly one immediate retry is still made, because a fresh connection is the whole point of the change and a platform whose monotonic clock advances during suspend must not be left with no recovery.
- **Backoff larger than the remainder:** If the next exponential delay exceeds the remaining window, then the sleep is truncated to the remainder, so the adapter never idles past its own deadline.
- **Minimum useful delay:** If the remaining window is shorter than 0.5 s, then the sleep is still 0.5 s, because a zero-length sleep fires requests that cannot observe a network comeback and each one is a potential double bill.
- **Unknown failure class:** If an exception matches neither a known transient type nor a permanent status code, then it is not retried, because `litellm`'s budget, PII, and guardrail exceptions are bare `Exception` subclasses and retrying a policy violation spends budget with no chance of success.
- **Status-code fallback:** If an unrecognized exception carries a `status_code`, then 408, 409, 429, and any `>= 500` retry while every other 4xx does not, so a future class classifies without a code change.
- **Rate limit:** If the provider answers 429, then it is transient, because backoff is the correct response to throttling.
- **Server error:** If the provider answers 5xx, then it is transient, per the Transient Resilience law.
- **Permanent client errors:** If the provider answers 400, 401, 403, 404, or 422, then exactly one request is made, because no amount of retrying fixes a bad key, a bad model name, or a malformed request.
- **Context window exceeded:** If the prompt is longer than the model accepts, then `ContextWindowExceededError` is not retried, because the same oversized request cannot succeed and today it is sent — and paid for — three times.
- **Transport versus policy:** If the failure is `BudgetExceededError`, `BlockedPiiEntityError`, a guardrail exception, or a Teddy `ConfigurationError`, then it is not retried, because it is not a transport failure.
- **First attempt is never truncated:** If a single generation legitimately runs for minutes, then the configured `timeout` still applies to it, because the window bounds when attempts may start and must never clip a healthy long generation.
- **Interrupt during a retry sleep:** If the user presses `q` mid-window, then the run stops as it does today, because the sleep happens on the `run_interruptible` worker rather than the main thread.
- **Empty completions are unaffected:** If the provider returns an empty body, then `PlanningService`'s own empty-content loop still governs, because that is a content problem rather than a transport one.
- **Pass-through preserved:** If the completion parameters are assembled, then the `llm:` block is forwarded unchanged, because the documented contract sells every key as a direct litellm setting and a Teddy key there would make that promise conditionally true.
- **Double billing:** If a retry repeats a completion the provider had already generated, then one turn is paid for twice, which the window bounds and the error message does not hide.

## Key Unknowns
- [ ] [Technical] Library-level retry ownership on the openai chat path: whether `litellm.completion` issues exactly one HTTP request per invocation, or retries `max_retries` times inside each of our attempts (the chat transformation pops `max_retries` from `optional_params`, and `openai.DEFAULT_MAX_RETRIES` is `2` on 2.30.0). Design Sensitivity: if one request → the window is the entire budget and only the classification changes; if it retries → our window is multiplied by the library's attempts and the double bill with it, so the fix is dropping `max_retries` from the bundled default (pass-through preserved for anyone who re-adds it) rather than overriding a user's key at the call site, and the probe must quantify the multiplication before the window is trusted.

## Impact
1. `[NEW]` `src/teddy_executor/core/utils/retry_budget.py` — a pure budget holding the retry constants (`RETRY_WINDOW_SECONDS = 30.0`, `BACKOFF_CAP_SECONDS = 5.0`, `MINIMUM_USEFUL_DELAY_SECONDS = 0.5`) and taking an injected `Callable[[], float]` monotonic clock; it records the window's start and answers, per failed attempt, either the delay to sleep before the next attempt or a refusal, encoding the truncated backoff, the minimum useful delay, and the single spent-window grace retry.
2. `[NEW]` `docs/architecture/core/utils/retry_budget.md` — the component page for the new utility, stating the clock choice and its suspend behaviour as the reason the budget is monotonic.
3. `[EXTEND]` `LiteLLMAdapter.__init__` — accept the injected monotonic clock alongside the existing time service, so the budget is constructed per call with no global state.
4. `[MIGRATE]` `LiteLLMAdapter.get_completion` — drive the loop from the budget instead of an attempt count, keep the raise site so the failure still surfaces as `LlmApiError` with the attempt count and the window in its message, and forward `final_params` to `litellm.completion` unchanged.
5. `[MIGRATE]` `LiteLLMAdapter._should_retry_completion` — split classification from scheduling: a transient-failure predicate (connection, timeout, 429, 5xx, 408/409, plus the status-code fallback) beside the existing two-pronged auth fast-fail, with every other failure rejected outright; the scheduling half moves into the budget.
6. `[EXTEND]` `docs/architecture/ARCHITECTURE.md` — add the retry constants to the documented-exception sentence that currently names `InterruptGuard.GRACE_WINDOW_SECONDS`, `ShellAdapter._POLL_INTERVAL_SECONDS`, `interruptible_call._POLL_SECONDS`, and the waiting-indicator frames; register the utility in the component map and the Retry Window term in the ubiquitous language.
7. `[MIGRATE]` The retry tests — restate `test_retry_all_errors_with_exponential_backoff` as transient-only, keep the SSL and exhaustion cases driven by the injected clock, rewrite the context-window and permanent-4xx cases, re-derive the concurrent-call count, and pass the clock at every direct construction site.
8. `[MIGRATE]` `docs/architecture/adapters/outbound/litellm_adapter.md` — replace the attempt-counted retry description with the window, the taxonomy, and the pass-through guarantee.
9. `[PRUNE]` The attempt-count-only sleep path inside `_should_retry_completion`, once the budget owns scheduling.

No configuration key is added anywhere: `config.yaml` and `ConfigSchema` stay untouched, which keeps `llm:` pass-through trivially true for every key.

## Deliverables
- [ ] **Harness** — Provide a scripted monotonic clock for tests, reusing the one the interrupt-guard cases drive `InterruptGuard(monotonic=...)` with and promoting it to `tests/harness/setup/` if it is currently private, so the budget and the guard advance time the same way and neither test sleeps.
- [ ] **Wiring** — Observe both outcomes through the adapter's public entry point with the litellm double: a transient failure retried to the window's bound and a permanent failure not retried, with the outgoing parameters asserted to equal the merged `llm:` block exactly.
- [ ] **Core** — Create the pure budget constant-and-arithmetic module with its injectable monotonic clock, unit-tested on the window, the truncated backoff, the minimum useful delay, the spent-window grace retry, and the status-code fallback; add its component page, register it in the component map, and extend the documented-exception sentence so the constants are declared rather than smuggled.
- [ ] **Adapter** — Implement transient classification and wire the budget into the completion loop, keeping the existing error type, the two-pronged auth fast-fail, and the configured timeout on every attempt.
- [ ] **Migration** — Rewrite the pinned retry tests and update the adapter and architecture documents so no surface still describes a retry-everything budget counted in attempts or claims a configurable window.
- [ ] **Cleanup** — Delete the attempt-counted scheduling path and confirm no production site decides a retry from an attempt count alone or adds a key to the `llm:` block.

## Implementation Notes
The probe resolves the single `[Technical]` unknown before the Adapter deliverable starts. Until it does, the window bounds only our own retries and the slice claims nothing about the total request count; a `max_retries` left in `llm:` is the user's setting to keep.

A second item stays recorded rather than fixed: `PlanningService._perform_generation_with_retry` still reads `llm.max_retries` — a litellm key — as its own empty-content attempt ceiling, and moving that to a Teddy-owned home would widen this slice past the reported defect. That loop has no `except`, so an adapter failure still propagates unchanged through it.

## Verification
1. **A transient failure is retried for the window, not for 1.5 s:**
   Point the run at a closed port with `llm.api_base: http://127.0.0.1:9` and run `uv run teddy start -m "hello"`.
   Verify the turn fails after roughly 30 s rather than ~1.5 s, and that the error names the attempts made and the window used.
2. **A permanent failure is not retried:**
   Set `llm.model` to a model name the provider does not serve and run the same command.
   Verify exactly one request is made and the failure surfaces immediately with no window-long wait.
3. **A failure that can never succeed stops paying three times:**
   Send a prompt longer than the model's context window so the provider rejects it as a context-length error.
   Verify exactly one request is made and the error surfaces at once, instead of the three identical oversized requests sent before this slice.
4. **The real scenario recovers:**
   Start a turn, close the lid (or force Sleep) for two minutes, then reopen it.
   Verify that if the network returns the turn completes without printing an error, and that if it does not, the failure reports the exhausted window instead of dying after about 1.5 s.
