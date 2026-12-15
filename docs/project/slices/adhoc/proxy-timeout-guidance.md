# Slice: Proxy Timeout Guidance and the llm.stream Guard
- **Status:** Completed
- **Milestone:** None (ad-hoc slice)
- **Depends On:** None
- **Specs:** None
- **Prototype:** None. One documentation deliverable and one validation rule, with no unresolved behaviour.
- **Component Docs:** [LiteLLMAdapter](/docs/architecture/adapters/outbound/litellm_adapter.md), [ILlmClient](/docs/architecture/core/ports/outbound/llm_client.md)
- **Scope Slug:** `proxy-timeout-guidance`

> **Partially superseded (2026-11-25):** the rejection message no longer points at the proxy recipe, so the prose below that describes it as doing so is historical. The guard's rule and reason stand as recorded, and the recipe continues to live in the [LiteLLMAdapter component doc](/docs/architecture/adapters/outbound/litellm_adapter.md) as standalone guidance rather than as an addressee of the error.

## Goal
A user running a local model behind Cloudflare or nginx loses a long generation to a hop idle timer and finds no in-product explanation of why or of what to change. Publish the working recipe, and make the one workaround people reach for fail loudly instead of silently burning three retries on an empty plan.

## Context
- `LiteLLMAdapter._prepare_completion_params`: Forwards every `llm.*` key verbatim to `litellm.completion`. The `llm` block carries no per-key schema, so `llm.stream: true` reaches litellm today.
- Consequence: litellm returns a `CustomStreamWrapper`, `PlanningService._extract_plan_content` finds no `choices` and returns an empty string, `_perform_generation_with_retry` burns `llm.max_retries` attempts, and an empty `plan.md` is written. The silence is the defect, not the flag. ([empty-plan-guard](empty-plan-guard.md) later made an exhausted streak raise instead of writing an empty plan, and [planning-attempts](planning-attempts.md) moved the attempt bound to the declared `plan.max_retries`.)
- `LiteLLMAdapter.validate_config`: Already returns human-readable error messages and already runs on every turn through `PlanningService._run_preflight_check`, which raises `ConfigurationError` on a non-empty list. It is the existing loud-failure seam, so the guard needs no new plumbing.
- Cloudflare (external): Error 524 fires when a proxied origin sends no response bytes within the Proxy Read Timeout, 125 seconds by default. Only the Enterprise plan can raise it, up to 6,000 seconds.
- Zero-code route: Cloudflare documents a DNS-only (grey cloud) subdomain as the remedy for requests expected to exceed that ceiling, which removes the edge from the request path and leaves nginx as the only timer. It requires a directly reachable origin, so it is unavailable behind CGNAT or behind a Cloudflare Tunnel that stays proxied.
- nginx (external): `proxy_read_timeout` defaults to 60 seconds and measures the gap between successive upstream reads; `proxy_buffering` defaults to `on`, which delays a streamed body.
- TeDDy's own ceiling: `llm.timeout` defaults to 300 seconds, so a 30-minute generation still dies client-side after both proxies are relaxed. The recipe is incomplete without it.
- Honest limit: Nothing client-side prevents the timeout. A heartbeat has no addressee, because both hops measure response-direction silence, and reconnecting restarts prompt evaluation from zero, because chat completions is stateless with no job handle to resume.
- Decision: Streaming is rejected as a half measure. It keeps the connection alive only once generation starts, leaving prompt evaluation and both timeout ceilings untouched, and it depends on the same proxy settings that solve the problem outright.
- Design invariant: The plan is still validated before presentation, and `plan.md` is written only after a completion succeeds.

## Scenarios

> As a user whose long generation dies behind a proxy, I want the documented recipe so that I can fix my own ingress without tracing the adapter.

```gherkin
Given a user running a local model behind Cloudflare and nginx
When a long generation fails with 524 or 504
Then the LiteLLMAdapter component doc names the ceiling, the DNS-only route, the nginx settings, and the llm.timeout caveat
And it states the precondition that rules the DNS-only route out behind CGNAT or a proxied tunnel
```

> As a user who reached for the obvious workaround, I want a clear refusal instead of three silent retries.

```gherkin
Given llm.stream is set to a truthy value
When a turn starts
Then preflight fails with a message naming the key, explaining that streaming is unsupported, and pointing at the proxy recipe
And no completion request is issued and no plan file is written
```

> As a user who never set the key, I want the default path untouched.

```gherkin
Given llm.stream is absent or falsy
When validate_config runs
Then it returns exactly the messages it returns today
```

## Edge Cases
- **Boolean `true`**: If `llm.stream: true`, then validation reports the key, because the pass-through would silently break the turn.
- **String `"true"`**: If env interpolation yields the string `"true"`, then validation reports the key, because a truthy non-empty string enables the same broken path.
- **`false` or absent**: If the key is `false`, `"false"`, or absent, then validation reports nothing, because the default path is unchanged.
- **Message quality**: If the key is reported, then the message names `llm.stream`, states that streaming is unsupported by design, and points at the proxy guidance, because a vague refusal only relocates the confusion.
- **No artifact left behind**: If preflight rejects, then `plan.md` is never written, because a turn that cannot proceed must not leave a file behind.
- **Auth error ordering**: If the key is rejected alongside a missing API key, then both messages appear, because preflight reports the complete set rather than the first fault.

## Key Unknowns
None. The pass-through, the extraction path, and the preflight seam are established by static reading, and both deliverables are one documentation change plus one validation rule.

## Impact
1. `[EXTEND]` `LiteLLMAdapter.validate_config` — Append a message when `llm.stream` is truthy, accepting a YAML boolean or the `"true"`/`"false"` string env interpolation produces.
2. `[MIGRATE]` `docs/architecture/adapters/outbound/litellm_adapter.md` — Record that streaming is rejected and why, and document the proxy recipe in the parameter-merge section.
3. `[PRUNE]` The silent empty-plan path — Preflight rejects the global key, and the parameter-merge point rejects a truthy `stream` arriving from any layer, so the persona overlay cannot reintroduce it.

## Deliverables
- [x] **Interface** — Extend `validate_config` with the `llm.stream` rejection and unit tests for boolean `true`, string `"true"`, `false`, `"false"`, and absent.
- [x] **Wiring** — Prove the preflight seam end to end: a `PlanningService`-level test asserting `ConfigurationError` is raised before any completion call and that no plan file is written.
- [x] **Migration** — Document streaming's rejection and the proxy recipe (the 125 second Cloudflare ceiling, the DNS-only route with its CGNAT and tunnel precondition, `proxy_read_timeout`, `proxy_buffering off`, and `llm.timeout`) in the parameter-merge section of `litellm_adapter.md`.
- [x] **Interface** — Reject a truthy `stream` where the completion parameters are merged, so a persona-level `agents.<persona>.stream` cannot bypass the global-key preflight, with unit tests for boolean `true`, string `"true"`, `false`, `"false"`, and absent on the overlay path.
- [x] **Cleanup** — Confirm no remaining code path can hand `llm.stream` to the completion call, and that the component doc's parameter-merge section states the rejection.

## Implementation Notes
- The proxy recipe lives only in the `LiteLLMAdapter` component doc. The user-facing README is deliberately left alone: a deployment-specific ingress recipe reads as bloat there and duplicates the adapter contract that already owns the `llm.*` pass-through.

- **Interface:** `validate_config` appends the `llm.stream` rejection before the `if not errors:` gates, so a missing API key and a truthy flag are reported together instead of the first fault masking the second. `_is_truthy_flag` normalizes the value: a string compares case-insensitively against `"true"`, because env interpolation yields the literal `"false"` and a bare `bool()` would read it as enabled; non-strings fall back to native truthiness. Covered by `tests/suites/unit/adapters/outbound/test_litellm_adapter_stream_guard.py`.
- **Interface:** The two retry tests in `test_litellm_retries.py` built their config double with a blanket `get_setting.return_value = {"model": "gpt-4o"}`, so every key resolved to that dict and `llm.stream` came back truthy. They now use the shared `mock_config` fixture, which answers per key and leaves the flag absent.
- **Wiring:** `test_preflight_rejects_truthy_stream_before_completion_or_plan_write` assembles `PlanningPorts` by hand with the real `LiteLLMAdapter` on the `llm` field and harness doubles for the other six ports, rather than overriding the container's `ILlmClient` registration: `punq` shadows a re-registered instance, so an override can silently fail to take effect. The test asserts the boundary three ways — the raise matched on `llm.stream`, `provider.completion_calls == []`, and `mock_fs.write_file` never called. The last one is stronger than the deliverable's wording: `_run_preflight_check()` runs before the `input.md` write, so an uncalled `write_file` proves neither turn artifact was produced, not merely `plan.md`.
- **Wiring:** The litellm provider double moved out of the adapter test module into `tests/harness/setup/litellm_doubles.py` as `FakeLitellmProvider`, now recording every `completion` call and raising `AssertionError` if the request path is reached. Both the adapter unit tests and the service boundary test therefore share one fake, and the swap was verified behaviour-neutral (6 passes before and after).
- **Migration:** The recipe got its own `### Proxy timeouts and the rejected llm.stream` topic rather than being appended to "Parameter merge precedence", which describes a four-level precedence ladder — a different subject from an ingress configuration problem — and folding the two would blur both. It sits directly after that paragraph, and the Data Contracts bullet cross-references it, so the deliverable's intent (the recipe reads as part of the parameter-merge story) holds without overloading the precedence prose.
- **Migration:** The Data Contracts bullet had to be corrected in the same pass: it claimed "the entire `llm` section passes through to `litellm.completion()`", which the shipped guard contradicts for exactly one key. It now reads "passes through …, except `llm.stream`, which preflight rejects", and `validate_config` lists the rejection as a postcondition placed between key-requiredness and provider resolution, mirroring the code's own check order. The six external facts (Cloudflare's 125 second ceiling and Enterprise-only raise, the DNS-only route with its CGNAT and tunnel precondition, nginx's `proxy_read_timeout` default and `proxy_buffering on`, and `llm.timeout`'s 300 second default) are documented-default claims read from vendor docs, not behaviour the suite can pin, so they are prose that needs re-checking rather than a contract.
- **Cleanup audit:** The global-key guard is complete: `get_completion` has exactly one caller (`PlanningService._perform_generation_with_retry`), `_prepare_completion_params` has exactly one caller (`get_completion`), and no other wrapper reaches `litellm.completion` with an `llm` block. The persona overlay is a genuine second path, though. `YamlConfigAdapter.get_setting("agents")` returns the raw interpolated mapping, because `agents` is a known top-level group but not a typed schema field, so it never takes the declared-key branch; `_validate_agents_block` checks the block shape, the persona name types, and case-duplicate names, but never the keys inside an entry; and `resolve_agent_llm_overrides` returns `dict(entry)` wholesale, dropping only a blank `model`. So `agents.<persona>.stream: true` survives into `llm_overrides` and `_prepare_completion_params` merges it into the completion call while `validate_config` reads only the global `llm.stream` and reports nothing — the same silent empty-plan failure this slice exists to remove, reachable through a configuration surface the README documents as accepting llm settings. The guard therefore moves to the merge point as well, rather than the gap being documented as a limitation: preflight stays, because it fails cheaply before `input.md`, token counting, hydration, and every network call, and the merge point backs it up because it is the one place that sees all four layers.
- **Interface (overlay backstop):** The merge guard lives in `_prepare_completion_params` because that is the only point that sees all four layers — runtime `**kwargs`, the global `llm` block, the persona `llm_overrides`, and the per-call `model`. Preflight stays because it fails before `input.md`, token counting, hydration, and every network call, while the merge guard is the backstop that catches what a persona entry smuggles past the global-key read. Both emit the same module constant `_STREAM_REJECTION_MESSAGE`, so the refusal wording cannot drift between the two layers, and both reuse `_is_truthy_flag`, so a `"false"` string from env interpolation still reads as disabled.
- **Interface (overlay backstop):** The truthy-overlay cases drive the public `get_completion` boundary with `FakeLitellmProvider`, proving `ConfigurationError` fires before any request; the absent guard was observed as `2 failed, 9 passed` with `LlmApiError` only after the fake provider was reached, and Green reported `11 passed` with the neighbouring preflight, retry, and planning-boundary modules at `23 passed`. The falsy/absent overlay cases assert directly on `_prepare_completion_params` because the harness exposes no public seam for the merge point and the provider double fails loudly on any completion; that private-method assertion is recorded as debt rather than a contract.
- **Cleanup:** The residual-path audit found no third surface. `litellm.completion` is reached from exactly two sites, both in the adapter: `get_completion` after `_prepare_completion_params`, and `_handle_hydration_retry`, which is handed the already-guarded `final_params` and never re-merges. `params.update` runs only twice, for the global `llm` block and the persona overlay, both above the merge guard, so no layer can add a `stream` key behind the check. The two other `resolve_agent_llm_overrides` consumers are display and resolution only: `session_orchestrator` feeds the overlay into `resolve_effective_model`, `get_context_window`, and `get_text_token_count`, and `session_cli_handlers` renders it in the identity banner, so neither issues a completion and both reach the LLM solely through `ILlmClient.get_completion`. The `_validated` one-shot flag is not a leak either, because the merge guard re-reads the merged parameters on every call.
- **Cleanup:** The recipe became its own `### Proxy timeouts and the rejected llm.stream` topic rather than a paragraph appended to "Parameter merge precedence". The precedence paragraph describes a four-level ladder, which is a different subject from an ingress configuration problem, so the topic sits directly after it and the Data Contracts bullet cross-references it; the deliverable's intent holds without overloading the precedence prose. The component doc also gained the `stream_rejected` class invariant, because the operation contract states what `get_completion` refuses while the invariant states the property that no request path may violate. The As-Built update covered both components in the slice's Impact section, and the Documentation sweep confirmed the preflight-only wording is gone everywhere; the README's blanket "all `llm.*` settings pass through" sentence is the single remaining divergence and is left untouched by user decision.
- **Verification:** The quality audit confirmed no skeleton responses or stubs remain in the touched production files, that every `llm.stream` reference resolves to the shared constant, the preflight append, or the merge guard, and that `validate_config` is reached only from `PlanningService._run_preflight_check` and the adapter's own lazy guard. The sole residual finding — function-based `monkeypatch.setattr` on the `litellm` module in four pre-existing test modules, a shape `TID251` cannot catch — was classified systemic rather than slice-scoped, because remediating it needs scripted responses on `FakeLitellmProvider` plus four module rewrites, and was recorded as a Milestone 5 requirement with file-and-line precision and the rule-ratchet sequencing. `make test` remains green at 2428 passed, 5 skipped.

## Verification
1. **Loud rejection:**
   Set `llm.stream: true` in `.teddy/config.yaml` and run `uv run teddy start -m "hello"`.
   Confirm the turn fails with a message naming `llm.stream`, and that no `plan.md` appears in the turn directory.
2. **Default path untouched:**
   Remove the key and run the same command.
   Confirm the turn proceeds normally.
3. **Documentation completeness:**
   Read the `Proxy timeouts and the rejected llm.stream` section of `docs/architecture/adapters/outbound/litellm_adapter.md`, which follows the parameter-merge paragraph.
   Confirm it names the 125 second ceiling, the DNS-only route, the CGNAT and tunnel precondition, `proxy_read_timeout`, `proxy_buffering off`, and `llm.timeout`, and that it names both rejection layers — preflight for the global key and the parameter-merge point for a persona overlay.
