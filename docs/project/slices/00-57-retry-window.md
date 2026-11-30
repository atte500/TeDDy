# Slice: Monotonic Retry Window over Transient Failures Only
- **Status:** In Progress
- **Milestone:** None (ad-hoc)
- **Depends On:** None
- **Specs:** None
- **Prototype:** [spikes/prototypes/retry-window/](/spikes/prototypes/retry-window/) — six measured probes (library retry loop, adapter retry loop, retry-knob matrix, uncoupled window loop, refused socket, hanging socket); both `[Technical]` unknowns are resolved by their numbers.
- **Component Docs:** [LiteLLMAdapter](/docs/architecture/adapters/outbound/litellm_adapter.md), [ILlmClient](/docs/architecture/core/ports/outbound/llm_client.md), [InterruptGuard](/docs/architecture/core/utils/interrupt_guard.md)
- **Scope Slug:** `retry-window`

## Goal
A run that wakes from idle sleep survives the dead socket and completes on its own, because the completion retry is bounded by a 30 s window of elapsed monotonic time over transient failures only, while every `llm:` key still reaches litellm as configured and the adapter stops reading any of them as its own attempt ceiling.

## Context
- The failure: idle sleep freezes the process holding a live socket. On wake the socket is dead, the first completion attempt fails, and nothing above the model call catches that error, so the run prints `Error: …` and exits 1. Screen lock is not involved, because a lock delivers no signal and stops nothing.
- `LiteLLMAdapter.get_completion`: reads the attempt ceiling with `final_params.get("max_retries")` (`litellm_adapter.py:149`), defaults to `3` (`:150`), and loops `range(max_attempts)` (`:153`).
- `LiteLLMAdapter._should_retry_completion` (`:245-266`): fast-fails auth through `_is_auth_error`, which matches a `_AUTH_ERROR_HINTS` substring **or** an `isinstance` against `litellm.AuthenticationError`; every other exception retries with `delay = 0.5 * (2**attempt)` (`:258`) slept through the injected `ITimeService` (`:259-264`). Three attempts therefore span roughly 1.5 s of backoff regardless of what failed.
- The mismatch in one sentence: the budget is counted in attempts while the damage is measured in time until the network returns. Immediately after wake the socket errors in milliseconds, so all three attempts burn out while the interface is still reassociating.
- Over-broad classification: every non-auth failure retries, so a `ContextWindowExceededError` — a 400 that can never succeed — sends three identical oversized requests and pays for all three. That contradicts the Transient Resilience law, which permits retrying only known transient modes (SSL, Timeout, 5xx).
- Measured taxonomy: `litellm`'s hierarchy carries status codes where they matter (`AuthenticationError` 401, `PermissionDeniedError` 403, `NotFoundError` 404, `BadRequestError` 400, `ContextWindowExceededError` 400, `UnprocessableEntityError` 422, `RateLimitError` 429) and leaves the connection classes status-less (`APIConnectionError`, `Timeout`, `ServiceUnavailableError`, `InternalServerError`, `BadGatewayError`). `exception_mapping_utils.py` translates every SDK error into those types, so one allow-list covers all providers.
- Transport and policy are different families: `BudgetExceededError`, `BlockedPiiEntityError`, and the guardrail exceptions derive from bare `Exception` rather than `APIError`, so retrying them repeats a policy violation and spends more budget. The predicate therefore also reads `getattr(error, "status_code", None)`, so a future class carrying a code classifies without a code change.
- litellm's own precedent is an allow-list, not a deny-list: `_should_retry(status_code)` retries 408, 409, 429, and any `>= 500`, and refuses every other 4xx.
- A second retry owner is unproven rather than assumed: `max_retries` is read with `.get()` and left in `final_params`, so it reaches `litellm.completion`, which reads it into `optional_params` (`litellm/main.py:1266`, `:1701`), and `openai.DEFAULT_MAX_RETRIES` is `2` on openai 2.30.0. It does produce a second retry loop inside each of our attempts, and the adapter's own attempt ceiling multiplies with it — the `[Technical]` unknown below measures the product, and the adapter no longer derives its ceiling from that key.
- Clock semantics decide the design: a monotonic clock does not advance while the machine sleeps (macOS `mach_absolute_time`, Linux `CLOCK_MONOTONIC`), whereas wall clock does. A monotonic window therefore measures awake retrying time and survives the suspend intact; a wall-clock window would be consumed by the sleep itself and leave zero recovery budget on wake.
- No monotonic clock on the injected port: `ITimeService` exposes `now`, `now_utc`, and `sleep` only. `InterruptGuard(monotonic: Callable[[], float])` is the established precedent for a raw injected clock, wired as `time.monotonic` at `container.py:255-257`, and its own docstring states the injection exists so tests advance time deterministically without sleeping.
- Retry sleeps do not block the main thread: `PlanningService` calls the adapter from inside `run_interruptible`, which polls every `_POLL_SECONDS = 0.05`, so a long window stays interruptible with `q` or Ctrl+C.
- `PlanningService._perform_generation_with_retry` (`:209-259`) reads the same `llm.max_retries` key (`:218-219`) for its empty-content loop (`:231`) and has no `except`, so an adapter failure propagates unchanged. That loop is a different concern and stays untouched.
- The `llm:` block is pure pass-through, documented twice (`config.yaml`: "all keys under `llm` pass directly to litellm"; `README.md`: "All `llm.*` settings pass directly through to LiteLLM"). `_prepare_completion_params` merges it wholesale, so this slice adds no key to it and removes no key from it.
- `final_params` is built once before the loop (`:145`) with `timeout: 300` already merged, so a hanging attempt costs up to five minutes whatever the retry window is; `llm.timeout` is the user-facing knob for that shape and the only bound on a single attempt, because the window never touches a completion parameter.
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
Then the `llm` block reaches litellm unchanged on every attempt, with no Teddy key added, removed, or overridden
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
- **Pass-through preserved:** If the completion parameters are assembled, then the `llm:` block is forwarded unchanged on every attempt — no key added, none removed, none overridden — because the documented contract sells every key as a direct litellm setting and a Teddy key there would make that promise conditionally true. The window decides only when an attempt may start and how long to sleep before it, and neither is a completion parameter.
- **Refused socket:** If the socket refuses the connection, then a forwarded `llm.max_retries` costs only unbilled connections and shortens recovery, because the SDK's inner loop bridges the outage inside one outer attempt — measured at 2 attempts / 5.32 s versus 5 attempts / 7.71 s with the key at `0`.
- **Hanging socket:** If the socket accepts the connection and never answers, then a single attempt runs until `llm.timeout` and the SDK retries that timeout inside it, measured at `timeout=2` as one outer attempt overrunning a 10 s window by 1.2 s. The window bounds only when attempts may start, so `llm.timeout` is the full remedy for this shape: at `30` the worst case is about two minutes against roughly 1200 s at the bundled `300`.
- **Double billing:** If a retry repeats a completion the provider had already generated, then one turn is paid for twice, which the window bounds and the error message does not hide.

## Key Unknowns
- [x] [Technical] Library-level retry ownership on the openai chat path — **resolved by measurement** (litellm 1.83.7, openai 2.30.0 with `openai.DEFAULT_MAX_RETRIES = 2`; a local server answering a permanent 500; one `litellm.completion` per arm):

  | completion parameters | HTTP requests |
  | --- | --- |
  | `max_retries=0` | 1 |
  | `max_retries=1` | 2 |
  | `max_retries=3` | 4 |
  | key absent | 3 |

  The library does retry inside each of our calls: `max_retries + 1` requests per invocation, and an absent key already yields 3 because `llms/openai/openai.py:683` reads `inference_params.pop("max_retries", 2)` into `_get_openai_client`. Driving the real adapter against the same server multiplies the two loops, because `LiteLLMAdapter.get_completion` reads that same key as its own attempt count:

  | `llm.max_retries` | HTTP requests | elapsed |
  | --- | --- | --- |
  | `3` (bundled default) | 12 | 12.41 s |
  | absent | 9 | 7.25 s |
  | `1` | 2 | 1.75 s |
  | `0` | 0 | 1.09 s |

  Total = `max_retries × (max_retries + 1)`. `llm.max_retries: 0` sends nothing at all and surfaces `LlmApiError: LLM completion failed: Unknown error`.

  Design Sensitivity resolved by uncoupling: the multiplication exists only because one config key is owned by two loops, so the adapter stops reading `llm.max_retries` as its own attempt ceiling and the user's key keeps its remaining job — how many times the openai client retries inside one attempt. That removes the product without adding a key, removing one, or overriding one, so the bundled default stays `3` and the pass-through guarantee holds for it. Dropping `max_retries` from the default would have been necessary and **not sufficient** (an absent key still yields 3 requests per adapter attempt through openai's own default of 2), and pinning `max_retries: 0` at the call site would have reached one request per attempt only by overriding a user key. `num_retries` is not a third lever: `main.py:1345-1346` makes it overwrite `max_retries`, and a truthy value routes the call through `completion_with_retries`, which imports `tenacity` and raises because it is not installed here.

- [x] [Technical] Post-sleep socket shape, and whether a forwarded retry loop can consume the window — **resolved by measurement** (a raw listener that drops every accepted connection for the refused shape, and one that accepts and never answers for the hanging shape; the hanging arms use `timeout=2` so the multiplication is visible in seconds instead of quarter hours):

  | one window-bounded loop, 30 s window, refused socket | outer attempts | connections | outcome |
  | --- | --- | --- | --- |
  | `max_retries=3` forwarded | 6 | 24 | exhausted in 31.2 s |
  | `max_retries=0` forwarded | 9 | 9 | exhausted in 30.0 s |
  | `max_retries=3`, network returns at 5 s | 2 | 7 | **recovered in 5.32 s** |
  | `max_retries=0`, network returns at 5 s | 5 | 5 | recovered in 7.71 s |
  | no outer window, `max_retries=3` alone | 1 | 4 | failed in 3.16 s |

  | one window-bounded loop, 10 s window, `timeout=2`, hanging socket | outer attempts | connections | elapsed |
  | --- | --- | --- | --- |
  | `max_retries=3` forwarded | **1** | 4 | 11.15 s (overrun +1.2 s) |
  | `max_retries=0` forwarded | 4 | 4 | 11.74 s (overrun +1.7 s) |

  Two conclusions, both load-bearing. The outer window is load-bearing and the SDK loop does not replace it: with `max_retries=3` and no window the client gave up at 3.16 s against an outage that returned at 5 s, while both window arms recovered. And a forwarded retry loop is free on a refused socket — refused connections are never billed, so 3 forwarded recovered in 2 attempts instead of 5 — but unbounded on a hanging socket, because `timeout` is applied **per HTTP request** and the SDK retries timeouts, so one outer attempt costs `timeout × (max_retries + 1)` and the window is never consulted again.

  Design Sensitivity resolved: the window is kept and both keys are forwarded untouched on every attempt. The chosen design uncouples the attempt ceiling and bounds only when an attempt may start and how long to sleep between attempts, because the reported defect is the refused shape — recovered in 5.32 s by the window loop — and because it is the only option that touches no user key. Deriving a retry attempt's timeout from the remaining budget was considered and rejected: it overrides a user key, and it was insufficient anyway, since a post-wake hang lands on the first attempt it never touched. Pinning `max_retries: 0` at the call site was rejected outright for the same override. The hanging shape therefore stays bounded only by `llm.timeout`, which the user owns: about 1200 s at the bundled `300`, and about two minutes at `30`. Both socket shapes belong in the suite, because the refused shape is the one the window fixes and the hanging shape is the one it honestly cannot.

## Impact
1. `[NEW]` `src/teddy_executor/core/utils/retry_budget.py` — a pure budget holding the retry constants (`RETRY_WINDOW_SECONDS = 30.0`, `BACKOFF_CAP_SECONDS = 5.0`, `MINIMUM_USEFUL_DELAY_SECONDS = 0.5`) and taking an injected `Callable[[], float]` monotonic clock; it records the window's start and answers, per failed attempt, either the delay to sleep before the next attempt or a refusal, encoding the truncated backoff, the minimum useful delay, and the single spent-window grace retry. It reads and derives no completion parameter, so the budget can never alter what reaches litellm.
2. `[NEW]` `docs/architecture/core/utils/retry_budget.md` — the component page for the new utility, stating the clock choice and its suspend behaviour as the reason the budget is monotonic.
3. `[EXTEND]` `LiteLLMAdapter.__init__` — accept the injected monotonic clock alongside the existing time service, so the budget is constructed per call with no global state.
4. `[MIGRATE]` `LiteLLMAdapter.get_completion` — stop deriving the attempt ceiling from `final_params["max_retries"]`, which is what multiplies the two loops and what makes `max_retries: 0` mean zero attempts; drive the loop from the budget instead of an attempt count, keep the raise site so the failure still surfaces as `LlmApiError` with the attempt count and the window in its message, and forward `final_params` to `litellm.completion` untouched on every attempt, because the window decides only when an attempt may start and how long to sleep before it.
5. `[MIGRATE]` `LiteLLMAdapter._should_retry_completion` — split classification from scheduling: a transient-failure predicate (connection, timeout, 429, 5xx, 408/409, plus the status-code fallback) beside the existing two-pronged auth fast-fail, with every other failure rejected outright; the scheduling half moves into the budget. A forwarded `llm.max_retries` still retries transient failures inside each attempt, so this predicate decides only whether the window loop takes another attempt.
6. `[EXTEND]` `docs/architecture/ARCHITECTURE.md` — add the retry constants to the documented-exception sentence that currently names `InterruptGuard.GRACE_WINDOW_SECONDS`, `ShellAdapter._POLL_INTERVAL_SECONDS`, `interruptible_call._POLL_SECONDS`, and the waiting-indicator frames; register the utility in the component map and the Retry Window term in the ubiquitous language.
7. `[MIGRATE]` The retry tests — restate `test_retry_all_errors_with_exponential_backoff` as transient-only, keep the SSL and exhaustion cases driven by the injected clock, rewrite the context-window and permanent-4xx cases, re-derive the concurrent-call count, and pass the clock at every direct construction site.
8. `[MIGRATE]` `docs/architecture/adapters/outbound/litellm_adapter.md` — replace the attempt-counted retry description with the window, the taxonomy, and the pass-through guarantee.
9. `[PRUNE]` The attempt-count-only sleep path inside `_should_retry_completion`, once the budget owns scheduling.

No configuration key is added, removed, or overridden anywhere: `config.yaml` and `ConfigSchema` stay untouched, and every `llm:` key reaches litellm on every attempt with the user's own value, so the pass-through guarantee is absolute. A single attempt, the first one included, is bounded only by `llm.timeout` and by the SDK's own retries inside it, and the adapter component page must state that plainly instead of promising a bound the window does not provide.

## Deliverables
- [x] **Harness** — Promote the private `_FakeClock` from `tests/suites/unit/core/utils/test_interrupt_guard.py` into `tests/harness/setup/` as the one scripted monotonic clock, so the budget and the guard advance time the same way and neither test sleeps. It is the clock the `InterruptGuard(monotonic=...)` cases already drive. A second private fake, `ControllableClock` in `tests/suites/unit/adapters/outbound/test_console_waiting_indicator.py`, stays where it is unless the Developer folds it into the promoted one; no third fake is added.
- [x] **Wiring** — Observe both outcomes through the adapter's public entry point with the litellm double: a transient failure retried to the window's bound and a permanent failure not retried, with every attempt's outgoing parameters asserted to equal the merged `llm:` block exactly.
- [x] **Core** — Create the pure budget constant-and-arithmetic module with its injectable monotonic clock, unit-tested on the window, the truncated backoff, the minimum useful delay, the spent-window grace retry, and the status-code fallback; add its component page, register it in the component map, and extend the documented-exception sentence so the constants are declared rather than smuggled.
- [x] **Adapter** — Implement transient classification and wire the budget into the completion loop, keeping the existing error type and the two-pronged auth fast-fail, and forwarding the merged completion parameters untouched on every attempt.
- [x] **Migration** — Rewrite the pinned retry tests and update the adapter and architecture documents so no surface still describes a retry-everything budget counted in attempts or claims a configurable window.
- [x] **Cleanup** — Delete the attempt-counted scheduling path and confirm no production site decides a retry from an attempt count alone or adds a key to the `llm:` block.

## Implementation Notes
The probe resolved the single `[Technical]` unknown before the Adapter deliverable starts, and it changed two numbers the slice had assumed:

1. **The budget is already far larger than the slice premise.** A permanent 500 against the bundled `llm.max_retries: 3` costs 12 HTTP requests and 12.41 s, not three requests and roughly 1.5 s, because every adapter attempt is itself retried by the openai client. Any timing or double-bill figure quoted for the window must be re-derived from the measured 12 / 9 / 2 requests for `max_retries` 3 / absent / 1.
2. **One request per attempt needs an explicit zero.** Dropping `max_retries` from the bundled default leaves openai's own default of 2 in force, i.e. 3 requests per attempt and 9 end-to-end. Reaching one request per attempt requires `max_retries: 0` on the completion call, which is the very key the pass-through contract promises to forward untouched. Both outcomes are measured and recorded in Key Unknowns; the choice belongs to the Adapter deliverable.
3. **`llm.max_retries: 0` is a latent defect rather than a valid configuration.** The adapter derives its attempt ceiling from the same key, so `0` means `range(0)`: zero completion attempts, no request sent at all, and `LlmApiError: LLM completion failed: Unknown error`. Whatever the window changes, an attempt ceiling of zero must stop meaning "send nothing and report an unknown failure".

4. **On a hanging socket the window bounds attempt starts only, and that limit is accepted deliberately.** `llm.timeout` is applied per HTTP request and the SDK retries timeouts, so one outer attempt costs `timeout × (max_retries + 1)`: measured at `timeout=2` the window loop made exactly **one** attempt, overran a 10 s window by 1.2 s, and was never consulted again — roughly 1200 s at the bundled `llm.timeout: 300`. Deriving a retry attempt's timeout from the remaining budget would have bounded it and was rejected: it overrides a user key, and it would not have helped, because the post-wake hang lands on the first attempt it never touched. The window therefore bounds when an attempt may start and how long to sleep between attempts, while `llm.timeout` — the user's own knob — is the only bound on a single attempt.
5. **Uncoupling keeps both bundled defaults meaningful.** Measured on a refused socket, forwarding `max_retries: 3` is not a cost but a benefit: a 5 s outage recovered in 2 outer attempts / 7 connections / 5.32 s, against 5 attempts / 5 connections / 7.71 s with the key at `0`, because refused connections are never billed. The SDK loop is still no substitute for the window: alone, at `max_retries: 3`, it gave up at 3.16 s against that same 5 s outage.

`num_retries` is not an escape hatch around any of this: `main.py:1345-1346` lets it overwrite `max_retries`, and a truthy value routes the call through `completion_with_retries`, which imports `tenacity` and raises because it is not installed in this environment.

Every figure above is reproducible from the prototype folder: `request_count_probe.py`, `adapter_request_count_probe.py`, `retry_knob_matrix.py`, `uncoupled_window_probe.py`, `dead_socket_probe.py`, and `hanging_socket_probe.py`, each run as `uv run python spikes/prototypes/retry-window/<probe>.py`.

An impact audit confirms the seam is exactly as wide as `Impact` states. `llm.max_retries` has two production consumers — `litellm_adapter.py:149` and `planning_service.py:246-247` — plus the bundled `config.yaml:61`, and no third site derives an attempt ceiling from it. The scraper's own retry loop reads a different setting, `research.max_scraper_retries` (`web_scraper_adapter.py:292`), so it is not a sibling of the same key. `llm.timeout` has a single production reader, the adapter's default at `:211-212`. The two pinned retry test files named in `Context` both exist under `tests/suites/unit/adapters/outbound/`, so `Impact` item 7 rewrites real tests. No shared scripted clock exists yet: the `Harness` deliverable promotes the private `_FakeClock` and leaves the waiting-indicator `ControllableClock` alone.

A second item stays recorded rather than fixed: `PlanningService._perform_generation_with_retry` still reads `llm.max_retries` — a litellm key — as its own empty-content attempt ceiling, and moving that to a Teddy-owned home would widen this slice past the reported defect. That loop has no `except`, so an adapter failure still propagates unchanged through it.

The `Harness` deliverable is done and the two remaining consumers now share one clock. `tests/harness/setup/fake_clock.py` holds `FakeClock(start: float = 0.0)` with a bare `__call__() -> float` and an `advance(seconds)` that refuses a negative step through a native assertion, so an elapsed-time computation cannot silently invert; its own suite is `tests/suites/unit/test_fake_clock_harness.py`, and its page is `docs/architecture/tests/setup/fake_clock.md`. `test_interrupt_guard.py` was repointed at it and its private `_FakeClock` deleted, so the 21 tests across the harness suite and the guard suite pass unchanged — the substitution is behaviour-preserving because the promoted shape (default origin, forward `advance`) is exactly what the guard's escalation cases already used. The waiting indicator's private `ControllableClock` stays where it is, as the deliverable permits, and no third fake was introduced. The full suite stayed green at 3024 passed / 5 skipped, which is the evidence that a double used by roughly fifteen `InterruptGuard(monotonic=...)` construction sites is transparent to every other suite.

The `Wiring` deliverable is done and the seam is observed end to end through the adapter's public entry point. `tests/suites/acceptance/test_retry_window_wiring.py` drives `LiteLLMAdapter.get_completion` over an injected litellm double in two cases: a recurring transient failure, which ends on the window with `LlmApiError` naming the attempt count and the window, and a permanent client error, which costs exactly one request and no sleep. Both assert that every recorded call's kwargs equal the merged `llm:` block exactly, so the pass-through guarantee is pinned by evidence rather than by prose.

The adapter grew the loop the budget will move into a utility: `get_completion` now records the window's start, counts attempts, asks `_completion_retry_delay` for the next delay, and raises `LlmApiError` with `after {attempts} attempt(s) within a {window}s retry window`. `_is_transient_completion_error` classifies in three arms — a status code when the exception carries one, then `OSError`, then the type-name allow-list — and `_SERVER_ERROR_MIN_STATUS_CODE` names the `>= 500` bound beside the three status codes already in `_TRANSIENT_STATUS_CODES`, which is also what cleared the `PLR2004` finding the lint run raised against the bare literal.

Restating the pinned tests turned out to be the substance of the deliverable, because the default changed: a bare `RuntimeError` or `Exception` is now permanent, so every test whose purpose is "a transient failure is retried" scripts `ConnectionError` or a real `ssl.SSLError` instead, and every test whose purpose is "errors are wrapped" now asserts one request and no sleep. That is six unit-level assertions plus the integration flow, and the integration flow deliberately keeps a recovery shape — fail once, then succeed — because it resolves the adapter from the container, which carries the real `time.monotonic` against a time-service double that only records, so an always-failing transient there would compare real elapsed time against recorded sleeps and spin.

To make that hazard impossible in the unit suites, the promoted clock gained a companion: `sleep_advancing_clock(clock, recorded)` returns a sleep that records its delay and advances the same clock by it, so a suite scripting a recurring transient closes the window instead of looping forever while `pytest-timeout` sits inactive outside CI.

The `Core` deliverable is done and the arithmetic now lives behind an injected clock instead of inside the adapter. `src/teddy_executor/core/utils/retry_budget.py` holds the three code constants (`RETRY_WINDOW_SECONDS = 30.0`, `BACKOFF_CAP_SECONDS = 5.0`, `MINIMUM_USEFUL_DELAY_SECONDS = 0.5`), the generic status vocabulary (`TRANSIENT_STATUS_CODES` = 408/409/429 beside `SERVER_ERROR_MIN_STATUS_CODE = 500`), and `RetryBudget`, which records the window's start on construction and answers `delay_before_retry()` per failed attempt: a doubling backoff truncated to the remaining window and floored at the minimum useful delay, the single grace retry when the window is already spent, and `None` once that grace is used.

The split between core and adapter follows the knowledge each side owns. A status code is generic HTTP semantics, so `is_transient_status_code` lives in core; `APIConnectionError`, `RateLimitError` and the rest of the litellm naming stay in the adapter's allow-list, as does the auth fast-fail, so core imports no adapter library. The budget counts its own attempts because the grace-retry rule is phrased as the first failure — an ordinal only the budget can know — and `delay_before_retry()` asserts at least one begun attempt through a native assertion, so a premature call cannot hand out a free retry budget.

`tests/suites/unit/core/utils/test_retry_budget.py` covers 22 cases through the promoted `FakeClock`: the status vocabulary in both directions, the 1-based attempt ordinal, the minimum-delay first retry, the doubling sequence `[0.5, 1.0, 2.0, 4.0]`, the cap, the truncation to a 1.2 s remainder, the sub-minimum remainder, the grace retry, its exhaustion, a window that starts mid-clock, and the begun-attempt contract. The Red was a real `ModuleNotFoundError`, and the full suite then went from 3027 to **3049 passed / 5 skipped**, so the new module perturbed nothing.

Two things were deliberately left to later deliverables at the Core commit. The adapter then carried its own copy of the three constants and its private `_completion_retry_delay`, so the arithmetic existed twice for exactly one commit; the Adapter deliverable has since moved the loop onto the budget and deleted the copies. And the acceptance test still redefines `RETRY_WINDOW_SECONDS` and `MINIMUM_USEFUL_DELAY_SECONDS` locally rather than importing them, which the Migration deliverable will replace with the source of truth.

The `Adapter` deliverable is done, and it turned out narrower than `Impact` predicted because the `Wiring` commit had already done item 3: `LiteLLMAdapter.__init__` accepted the injected `monotonic` clock from that point on, so what remained was items 4, 5 and 9. `get_completion` now constructs `RetryBudget(self._monotonic)` once per call, calls `begin_attempt()` at the top of each iteration, sleeps whatever `delay_before_retry()` returns, and stops when it returns `None`; the raise site reads `budget.attempts` rather than a local counter, so the message still names the attempts made and the window used. `_completion_retry_delay` is gone, together with the adapter's copy of `RETRY_WINDOW_SECONDS`, `BACKOFF_CAP_SECONDS`, `MINIMUM_USEFUL_DELAY_SECONDS`, `_TRANSIENT_STATUS_CODES` and `_SERVER_ERROR_MIN_STATUS_CODE`; the status-code arm delegates to core's `is_transient_status_code`, while `_TRANSIENT_ERROR_TYPE_NAMES` and the two-pronged auth fast-fail stay in the adapter because they are litellm naming. `final_params` is still assembled once and forwarded unchanged on every attempt, which is what keeps the pass-through guarantee absolute.

This deliverable has no honest Red and the notes say so rather than dressing one up. The arithmetic being moved was character-for-character the arithmetic the `Core` commit already unit-tested at 22 cases, so any test written against the post-rewire seam would have passed before the rewire too. The one real coverage gap was that the status-code arm had no adapter-level case at all, so two were added and observed passing *before* the change — a `status_code=503` failure retried once with `[0.5]` slept, and a `status_code=422` failure costing exactly one request and no sleep. The guarantee this deliverable actually makes is that the whole suite stays green through a behaviour-preserving rewire, which it did: the targeted four suites hold at 39 passed and the full suite went from 3049 to **3051 passed / 5 skipped**.

One decision is recorded rather than silently deferred. Removing the clock's default so no concrete value lives in `__init__` was planned but rejected: it is a breaking signature change on a seam with many construction sites, it mirrors `time_service` and `_litellm_provider` defaulting in that same constructor, and `LiteLLMAdapter` is an adapter rather than the core domain the DI law governs. Instead the composition root supplies `monotonic=time.monotonic` explicitly in `registries/infrastructure.py`, exactly as `container.py` already does for `InterruptGuard`, so production wiring is visible at the boundary rather than inherited from a fallback.

The adapter's component page was migrated inside the same deliverable rather than deferred to `Migration`, because the rewire is what made its retry section false: shipping a commit whose page describes an attempt-counted loop would have left the documentation contradicting its own source. `docs/architecture/adapters/outbound/litellm_adapter.md` now describes the window instead of an attempt count, names the classification taxonomy, states that the merged parameters reach the provider byte-identically on every attempt, records that `llm.max_retries` keeps only its client-level job, and says plainly what the window cannot bound — a single attempt costs up to `llm.timeout × (max_retries + 1)`, so lowering `llm.timeout` is the remedy for a hanging socket. Its dependency list gained the injected `monotonic` callable, and four invariants now pin `transient_only`, `window_bounded`, `params_forwarded_untouched` and the unchanged `auth_not_retried`. One claim was corrected while writing it: authentication is reached *through* classification rather than before it, since a 401 fails the shared status vocabulary, so the page does not attribute the fast-fail to ordering.

The same sweep found one surviving inaccuracy in that page: its Consumers entry still named `container.py` as the registration site, although `ILlmClient` is registered in `registries/infrastructure.py` — the file where this deliverable supplied `monotonic=time.monotonic`. The link now points at the file that actually registers the adapter and names the production clock it hands over, and `planning_service.md`'s statements about `llm.max_retries` were deliberately left alone because they describe the empty-content loop this slice does not touch.

The `Migration` deliverable is done, and it turned out to be much narrower than `Impact` item 7 predicted. Orientation found three of its four predicted items already discharged by earlier commits: the pinned retry assertions had already been restated on transient-only semantics by `Wiring`, so `ConnectionError` and a real `ssl.SSLError` drive the retry cases while a bare `RuntimeError` is permanent; `test_thread_safety_concurrent_calls` needed no re-derivation, because its five threads script no failure at all and each call succeeds on its first attempt, while a fresh `RetryBudget` per call means concurrency cannot interact with the window; and no stale retry-everything context-window case existed anywhere, so nothing was passing for the wrong reason.

What Migration uniquely owned was the shadow-literal removal, and it is done: `tests/suites/acceptance/test_retry_window_wiring.py` now imports `RETRY_WINDOW_SECONDS` and `MINIMUM_USEFUL_DELAY_SECONDS` from `core.utils.retry_budget` instead of redefining them, and its failure-message assertion interpolates `f"{RETRY_WINDOW_SECONDS:g}"` instead of the magic `"30"`, so the window the run holds the adapter to and the value its error message names cannot drift apart. The earlier argument for mirroring the constant locally — that the assertion should state the budget independently — was overridden deliberately: a copy of a declared product invariant is a second source of truth that drifts silently, which is why `Refactor`'s Shadow Logic rule forbids it, and the behavioural assertions on the summed sleeps survive the substitution intact.

The second half of the deliverable closed a genuine coverage gap rather than restating existing behaviour. The slice's Edge Cases require a prompt past the model's context window to cost exactly one request, and no test at any level asserted it: the acceptance file's permanent case scripts a bare `ValueError`, which exercises the status-less allow-list rather than the status-code arm, so a 400 rejecting an oversized prompt was unverified end to end. `test_context_window_exceeded_is_not_retried` now pins it at the adapter boundary. It is recorded as additive coverage and not as a Red, because a 400 was already proven non-transient by `test_retry_budget.py` and already exercised through the 422 adapter case — what it adds is the specific scenario the slice names, where the same oversized request would otherwise be sent and paid for repeatedly.

The gate on this deliverable is the count rather than a new behaviour: the targeted four suites went from 39 to **40 passed**, and the full suite from 3051 to **3052 passed / 5 skipped**, so exactly one assertion was added and nothing else moved. Both touched files were already formatted when the formatter ran, because the import block matched ruff's layout. The two documents `Impact` item 8 names needed no further change: `docs/architecture/adapters/outbound/litellm_adapter.md` was migrated inside the `Adapter` deliverable and `ARCHITECTURE.md`'s `Retry Window` term plus its documented-exception sentence were written by the `Core` deliverable, so neither still describes a retry-everything budget counted in attempts or a configurable window.

The `Cleanup` deliverable is done, and its audit reframed it. `Impact` item 9 — "the attempt-count-only sleep path inside `_should_retry_completion`" — had already been discharged by the `Adapter` commit: `max_attempts` and `_completion_retry_delay` return nothing in `src/`, classification now lives in `_is_transient_completion_error` with no scheduling inside it, and scheduling lives entirely in `RetryBudget`. The adapter's two references to `RETRY_WINDOW_SECONDS` are an import and the raise-site message, never a local copy of the constant. The parameter-mutation grep found exactly three sites — `del params["api_key"]`, `params["model"]`, `params["timeout"]` — all inside `_prepare_completion_params`, i.e. before `final_params` is assembled and before the loop starts, so the pass-through guarantee holds: nothing adds, removes, or overrides a completion key once the loop is running.

What was actually pruned were two artifacts of the rewire, both behaviour-preserving. The loop carried the identical pair `self._raise_specific_completion_errors(e)` + `break` twice — once for a permanent verdict, once for a spent window — and both paths did exactly the same two things to exactly the same exception, so one guard now covers both. And `_TRANSIENT_ERROR_TYPE_NAMES` still carried the builtin `"ConnectionError"` and `"TimeoutError"`, which the arm above it can never reach because both are `OSError` subclasses; their removal makes the list agree with its own docstring, which promises the library's status-less connection classes, and a comment records why they must not come back.

Because both edits preserve behaviour, this deliverable has no Red of its own: the Red for a Cleanup is that the suite is green before the pruning and stays green after it. The gate is therefore the count — the four targeted suites at **40 passed** and the unfiltered suite at **3052 passed / 5 skipped**, both unchanged from the Migration commit — and an unchanged number is the evidence that a prune left the suite's meaning intact rather than a shortfall in coverage. No new test was written, as the deliverable requires.

One decision is recorded rather than silently deferred. `test_status_coded_verdict_is_not_retried` (422) and `test_context_window_exceeded_is_not_retried` (400) share an execution path, but each is the only assertion for a distinct scenario the slice names — the status-code fallback arm and the context-window rejection — so collapsing them into one parametrized case would trade two named CI failures for one ambiguous one. They stay separate.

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
5. **A hanging endpoint is bounded by your own timeout, not by the window:**
   Start a listener that accepts and never answers (`nc -l 8443`), set `llm.api_base: http://127.0.0.1:8443/v1` and `llm.timeout: 5`, then run `uv run teddy start -m "hello"`.
   Verify the turn fails after roughly one attempt's `5 s × (max_retries + 1)` rather than after the 30 s window, because the window bounds only when attempts may start; lowering `llm.timeout` is the knob that shortens this shape.
