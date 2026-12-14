# Component Design: LiteLLMAdapter
- **Status:** Implemented
- **Classification:** Outbound Adapter
- **Source:** [`src/teddy_executor/adapters/outbound/litellm_adapter.py`](/src/teddy_executor/adapters/outbound/litellm_adapter.py)

## Purpose
Implements the `ILlmClient` outbound port using the `litellm` library. It provides multi-provider completions, token counts, context-window lookups, and cost telemetry, with lazy initialization, config validation, and a completion retry loop bounded by a window of elapsed monotonic time.

## Consumers
- [`PlanningService`](../../core/services/planning_service.md): Requests plan completions and computes the context-window and token budgets.
- [Composition Root](/src/teddy_executor/registries/infrastructure.py): Registers `LiteLLMAdapter` against `ILlmClient` and supplies the production `time.monotonic` the retry budget measures its window against.

## Dependencies
- [`IConfigService`](../../core/ports/outbound/config_service.md): Reads the `llm.*` settings and the API key.
- **`IOpenRouterHydrator`** (`teddy_executor.adapters.outbound.litellm_adapter`): An internal adapter-layer protocol that fetches live model metadata from OpenRouter.
- **`ITimeService`** (`teddy_executor.core.ports.outbound.time_service`): Injectable; supplies the retry backoff sleep. The composition root injects the shared `SystemTimeAdapter`, so a container-resolved client sleeps through the seam. A direct construction without it falls back to the real `time.sleep`.
- **`monotonic`** (`Callable[[], float]`): Injectable; the clock the ``RetryBudget`` measures its window against. The composition root supplies `time.monotonic` explicitly in `registries/infrastructure.py`, matching how it wires the `InterruptGuard`, so production wiring is stated at the boundary instead of inherited from a fallback. A direct construction without it falls back to `time.monotonic`.
- **`litellm`** (external): Imported lazily and silenced before and after import.
- **`tiktoken`** (external): Imported lazily for the text token count.

## Class Invariants
- `lazy_initialization`: The `litellm` import and the `ThreadPoolExecutor` are created lazily under `_init_lock`.
- `validated_flag`: `_validated` is guarded by `_init_lock`, so concurrent first calls validate exactly once.
- `auth_not_retried`: Authentication errors are never retried; they surface immediately as `ConfigurationError`, because an auth failure carries a 401 and the shared status vocabulary classifies it as permanent.
- `transient_only`: Only a transport failure earns another attempt. The predicate reads a status code first, then `OSError`, then the status-less type-name allow-list; every other failure — a permanent 4xx, a budget or PII violation, a guardrail rejection — stops the loop immediately, because retrying a verdict repeats a request that cannot work and pays for it again.
- `window_bounded`: The loop is bounded by a ``RetryBudget`` window of elapsed monotonic time, never by an attempt count and never by `llm.max_retries`, so a run that wakes from an idle suspend keeps its whole recovery budget instead of burning an attempt ceiling while the interface reassociates.
- `params_forwarded_untouched`: The merged completion parameters are assembled once and forwarded to `litellm.completion` byte-identically on every attempt. The budget reads and derives no completion parameter, so no key is added, removed, or overridden.
- `error_translation`: Provider failures surface as `LlmApiError`, `ConfigurationError`, or `ImageRejectionCandidateError`, never as a raw provider exception.
- `image_rejection_candidate`: A permanent, non-auth failure of a request that carried an `image_url` part raises `ImageRejectionCandidateError(model, digests, cause)` from a structural gate that runs *before* the hydration retry, because a provider reports an image refusal as a 404 that hydration would otherwise intercept and re-issue with the image still attached. Each digest is derived from the part's inline data URL. A transient fault stays on the retry window and an auth failure stays a `ConfigurationError`, so neither blames the image; the core strips the named digests and retries once, recording them only if the retry clears the failure.
- `stream_rejected`: No completion request is issued with a truthy `stream`, whether it arrives in the global `llm` block, a persona overlay, or a runtime kwarg.
- `cost_never_raises`: `get_completion_cost` returns `0.0` on any failure and never raises.
- `reported_cost_precedence`: `get_completion_cost` prefers the cost the response itself reports before any registry recompute, because it reflects the vendor that actually served the request. On an OpenRouter BYOK response the real spend is `usage.cost_details.upstream_inference_cost`, which outranks the waived `usage.cost` fee.
- `recorded_cost_signal`: A real price (reported, or a successful recompute including a free-model `0.0`) sets `_teddy_cost_recorded=True` on the response; the recompute-failure fallback `0.0` is left unmarked.
- `usage_int_only`: `get_token_usage` reads only genuine `int` values; a non-integer, an absent usage object, or an absent `prompt_tokens_details` block all read as `0` rather than a coerced guess.

## Inbound Ports
None — this is an outbound (driven) adapter.

## Outbound Ports
- **`ILlmClient`**: The driven contract implemented by this adapter. See the [ILlmClient design](../../core/ports/outbound/llm_client.md).
- **`IOpenRouterHydrator`**: An internal port consumed for OpenRouter metadata hydration.

## Data Contracts
- **`messages`** (`List[Dict[str, str]]`): The chat-completion payload.
- **`llm.*` config keys:** The `llm` section passes through to `litellm.completion()`, except `stream`, whether global or persona-level, which preflight and the parameter-merge point reject (see Proxy timeouts and the rejected `llm.stream`). The adapter reads `llm.model`, `llm.api_key`, and `llm.timeout` (default 300 seconds). Every other `llm.*` key, including `llm.max_retries`, passes through verbatim to `litellm.completion()` on every attempt; `llm.max_retries` bounds only the provider client's own retries inside one attempt, never TeDDy's empty-content regeneration loop, which is bounded separately by the declared `plan.max_retries`. A per-persona `llm_overrides` mapping layers over that block.
- **Model registry cache:** JSON at `.teddy/.model_registry_cache.json`, payload `{"version": 1, "fetched_at_epoch": <int>, "models": [...]}`, with a 7-day TTL.
- **`LlmApiError`** (`teddy_executor.core.ports.outbound.llm_client`): Raised after retry exhaustion on downstream provider failure.
- **`ImageRejectionCandidateError`** (`teddy_executor.core.domain.models.exceptions`): A `TeddyError` raised when a permanent, non-auth failure hit a request that carried an image part, carrying the rejecting `model`, the `digests` present in the failed request, and the original `cause`.
- **`ConfigurationError`** (`teddy_executor.core.domain.models.exceptions`): Raised for invalid configuration, missing keys, or authentication errors.
- **`TokenUsage`** (`teddy_executor.core.domain.models.token_usage`): Returned by `get_token_usage`; both counters are `int` and absent provider data reads as `0`.

## Operations

### `get_completion(messages, model=None, llm_overrides=None, **kwargs) -> Any`
- **Preconditions:** The config carries a model and, when the provider requires one, an API key. The merged parameters carry no truthy `stream`.
- **Postconditions:** Returns the provider completion object. The first call validates the config once; later calls skip validation. The `llm_overrides` overlay layers between the global `llm` block and the per-call `model`. A transient failure is retried until the budget's window is spent, and every attempt forwards the same merged parameters unchanged.
- **Exceptions:**
  - `ConfigurationError`: Model missing, required API key missing, authentication failure detected, or a truthy `stream` in the merged parameters, whether global or persona-level.
  - `LlmApiError`: A transient provider failure persisting until the retry window is exhausted; the message names the attempts made and the window used.
  - `ImageRejectionCandidateError`: A permanent, non-auth failure hit a request that carried an `image_url` part; the model, the digests present, and the original cause are carried on the error so the core can strip and confirm.

### `get_token_count(messages, model=None) -> int`
- **Postconditions:** Returns the token count from `litellm.token_counter`. That number includes one flat per-image charge — 85 per `image_url` part for every model and geometry — because litellm's `calculate_img_tokens` takes no model and cannot read the image's dimensions. The adapter reports the counter's figure unchanged; the core replaces the flat image contribution with the family-aware estimate (`correct_image_token_total` in `core.utils.image_tokens`) where the model and the image dimensions are both known, so the guardrail total tracks the family's documented per-image cost while text counting keeps the counter's own number.

### `get_text_token_count(text, model=None) -> int`
- **Postconditions:** Returns the token count of a raw string through the cached `tiktoken` encoding. Returns `0` for empty text.

### `get_token_usage(completion_response) -> TokenUsage`
- **Postconditions:** Returns the provider's own `usage.prompt_tokens` and its `usage.prompt_tokens_details.cached_tokens`, read through the shared `_extract_usage_value` and `_extract_detail_value` readers that the cost-failure diagnostics already use. Both readers return a value only for a genuine `int`, so a string, a float, an absent usage object, or an absent detail block reads as `0`. The result is provider accounting, never the pre-call request estimate.
- **Exceptions:** None — a response without usages yields a zeroed `TokenUsage` rather than raising.

### `get_completion_cost(completion_response, model_override=None) -> float`
- **Postconditions:** Returns the USD cost, reading the response before any registry recompute in this order: a positive `usage.cost_details.upstream_inference_cost` (OpenRouter BYOK spend) plus any reported fee; then `_hidden_params["response_cost"]`; then the OpenRouter `additional_headers["llm_provider-x-litellm-response-cost"]` header. A non-dict holder, an absent/`None` value, or a non-finite value falls through to the next source. When no reported cost is present it recomputes via `litellm.completion_cost`. On a real price (reported, upstream, or a successful recompute, including a free-model `0.0`) it sets `_teddy_cost_recorded=True` on the response so the display can trust the figure; the recompute-failure fallback `0.0` is left unmarked.
- **Postconditions:** On failure it logs with tiered severity (WARNING for a priced-model anomaly, DEBUG for an unpriced-model miss) and returns `0.0`.

### `validate_config(include_remote=False) -> List[str]`
- **Postconditions:** Returns configuration error messages, where an empty list means valid.
- **Postconditions:** Key-requiredness delegates to `litellm.validate_environment`, so keyless local models validate cleanly. A non-key requirement stays advisory.
- **Postconditions:** A truthy `llm.stream` is always reported — a YAML boolean `true`, or the string `"true"` that `${VAR}` interpolation produces — because the rest of the `llm` block passes through verbatim and streaming would silently yield an empty plan. A missing API key and the flag are reported together rather than one masking the other.
- **Postconditions:** When no earlier error exists and `llm.api_base` is unset, provider resolution runs under captured stdout. An unresolvable model then returns a paste-ready error naming `llm.model`.
- **Postconditions:** When `include_remote` is `True`, a connectivity check runs with a 10-second timeout.

### `get_context_window(model=None) -> int`
- **Postconditions:** Returns the model context window, or `0` when unknown. It pre-emptively hydrates an unknown model so first-turn telemetry shows real values.

### `validate_model(model=None) -> bool`
- **Postconditions:** Returns `True` when the model is known to `litellm` or when no override is given. Returns `False` for an unknown override.

### `supports_pricing(model=None) -> bool`
- **Postconditions:** Returns `True` when the model's registry entry carries `input_cost_per_token`. A non-dict registry is treated as unpriced.

### Cost-failure diagnostics identity
`_resolve_cost_model` prefers `completion_response.model` — the identity the registry recompute prices against — over the configured `model_override` for the anomaly summary and the WARNING-vs-DEBUG tier. A routing override (e.g. `openrouter/foo`) absent from the registry therefore never downgrades a real priced-model failure to DEBUG, and the logged identity matches the model actually priced.

### BYOK cost accounting
OpenRouter reports two figures on a response. `usage.cost` is what OpenRouter charges for the request; under BYOK that is a fee of 5% of list price, waived while the monthly free allowance lasts, so it is frequently `0.0`. `usage.cost_details.upstream_inference_cost` is what the user's own provider actually billed. litellm mirrors `usage.cost` into `_hidden_params` but preserves `usage.cost_details` verbatim on the response, so the adapter reads the upstream field directly: a positive value wins, with any reported fee added on top. OpenRouter reports `0` or `null` for the upstream field on non-BYOK requests, so those keep the fee as their authoritative figure.

### Parameter merge precedence
`_prepare_completion_params` layers four sources, lowest first: runtime `**kwargs`, the global `llm` block, the per-persona `llm_overrides`, then the per-call `model`. The overlay merge is a one-level `dict.update`, so a mapping-valued key such as `extra_headers` replaces the global value wholesale. The blank-`api_key` drop and the default-timeout arm run after the overlay merge, so a blank persona `api_key` still replaces the global value and is then dropped to the provider default. An absent overlay leaves the merged parameters byte-identical to the pre-overlay path.

After the merge, a truthy `stream` raises `ConfigurationError` with the same message preflight emits. That is the backstop: preflight reads only the global `llm.stream`, so a persona-level `stream` would otherwise reach the completion call and silently yield an empty plan.

### Proxy timeouts and the rejected `llm.stream`
Every `llm.*` key except `stream` passes through to the completion call. `stream` is rejected in two places — preflight, which reads the global `llm.stream`, and the parameter-merge point, which catches a truthy `stream` from any layer including a persona overlay — because plan generation reads one complete, non-streamed response: a stream wrapper carries no `choices`, so the turn would burn its retries on an empty plan. It is also the wrong remedy for a timeout — it keeps the connection alive only once generation starts, leaves prompt evaluation and both proxy ceilings untouched, and still depends on the ingress settings that solve the problem outright.

A long generation behind a reverse proxy dies on a hop's idle timer. Two ceilings sit in front of TeDDy's own:

- **Cloudflare:** Error 524 fires when a proxied origin sends no response bytes within the Proxy Read Timeout, 125 seconds by default. Only the Enterprise plan can raise it, up to 6,000 seconds.
- **nginx:** `proxy_read_timeout` defaults to 60 seconds and measures the gap between successive upstream reads; `proxy_buffering` defaults to `on`, which delays a streamed body. Raise the timeout to cover the whole generation and set `proxy_buffering off`.

The zero-code route past the Cloudflare ceiling is a DNS-only (grey cloud) subdomain: it removes the edge from the request path and leaves nginx as the only timer. It requires a directly reachable origin, so it is unavailable behind CGNAT or behind a Cloudflare Tunnel that stays proxied.

Both hops only buy time. `llm.timeout` defaults to 300 seconds and still kills a 30-minute generation client-side, so raise it alongside the proxies. Nothing client-side prevents the timeout: a heartbeat has no addressee, because both hops measure response-direction silence, and reconnecting restarts prompt evaluation from zero, because chat completions is stateless with no job handle to resume.

### Retry window and classification
`get_completion` constructs one ``RetryBudget`` over the injected clock per call. Each iteration records an attempt, and a failed attempt either stops the loop or yields the delay to sleep before the next one: a doubling backoff capped at five seconds and truncated to the remaining window, floored at half a second, plus exactly one grace retry when the window is already spent. The loop ends when the budget answers `None`, and the raise site names the attempts made and the window used.

`llm.max_retries` is no longer read as an attempt ceiling. It keeps its remaining job — how many times the provider client retries inside one attempt — so the adapter's outer loop and the client's inner loop no longer multiply, and `llm.max_retries: 0` stops meaning "send nothing at all".

Classification splits by what can succeed on another attempt. A status code wins when the exception carries one, and the generic HTTP semantics live in core: 408, 409, 429 and any 5xx retry, while every other 4xx and any 3xx stop immediately. A status-less failure falls to `OSError` — the raw socket layer an idle suspend leaves behind — and then to the `_TRANSIENT_ERROR_TYPE_NAMES` allow-list, which carries the library's status-less connection and server-error class names. Everything else is permanent by default, because litellm derives its budget, PII and guardrail exceptions from bare `Exception`, so retrying one repeats a policy violation and spends the window with no chance of success.

### Authentication handling
`_is_auth_error` keeps its two-pronged fast-fail: a `_AUTH_ERROR_HINTS` substring match or an `isinstance` against `litellm.AuthenticationError`. A match raises `ConfigurationError` with the original message preserved. An auth failure reaches that arm through classification rather than ahead of it, because a 401 fails the shared status vocabulary, so a wrong or expired key costs exactly one request and no backoff.

### What the window does not bound
The window bounds when an attempt may start and how long to sleep between attempts. It never bounds a running attempt, so `llm.timeout` remains the only bound on a single generation, and the client inside one attempt applies that timeout per HTTP request and retries it itself. A socket that accepts the connection and never answers therefore costs up to `timeout × (max_retries + 1)` for one outer attempt — roughly 1200 seconds at the bundled `llm.timeout: 300` — with the window consulted only afterwards. Lowering `llm.timeout` is the remedy for that shape; the window is not.

### OpenRouter metadata hydration
`OpenRouterMetadataHydrator` implements `IOpenRouterHydrator`. It fetches the OpenRouter catalog for models absent from `litellm.model_cost`, caches the catalog at `.teddy/.model_registry_cache.json` with a 7-day TTL, writes atomically, and treats a missing or corrupt cache as empty. On a `NotFoundError`, the adapter extracts the model ID, hydrates `litellm.model_cost`, and retries once. A failed re-issue is translated — routed through the same specificity checks and otherwise raised as a translated `LlmApiError` — so a second failure cannot escape as a raw library exception. The `:nitro` and `:floor` OpenRouter routing suffixes are stripped when deriving the base model ID.
