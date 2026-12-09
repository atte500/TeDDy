# Slice: Web Fetch Failure Reasons
- **Status:** In Progress
- **Milestone:** None (ad-hoc slice; closes an unowned debt line recorded in [07-runtime-reliability](/docs/project/milestones/07-runtime-reliability.md))
- **Depends On:** None
- **Specs:** None
- **Prototype:** None
- **Component Docs:** [WebScraperAdapter](/docs/architecture/adapters/outbound/web_scraper_adapter.md), [WebContentService](/docs/architecture/core/services/web_content_service.md)
- **Scope Slug:** `fetch-reasons`

## Goal
Make a failed page fetch state its real cause — a proxy refusal, connection refused, a timeout, an origin status, or an exhausted user-agent budget — so an operator running TeDDy under a sandbox or allowlisting proxy learns which host the environment refused, instead of reading the generic "the page yielded no extractable text" that describes a parsing outcome for a request that never reached the origin.

## Context

- `WebScraperAdapter._fetch_with_ua` retries one URL across several user agents and converts every failure into `None`: `requests.exceptions.ConnectionError` and `requests.exceptions.Timeout` are caught together (`:194`) and fall to `return None` (`:198-201`), and a broad `except Exception` does the same. `403` and `406` take the same route on purpose, because those statuses are the trigger for trying trafilatura. The consequence is that no exception ever leaves the loop and no status code survives it.
- `_fetch_with_rotation` initialises `last_error: Exception | None = None` (`:214`), assigns it only from an error that was **raised** (`:222`), re-raises it when set (`:228-229`), and otherwise calls `self._get_trafilatura().fetch_url(url)` (`:232`). Because `_fetch_with_ua` returns rather than raises on failure, `last_error` is always `None` for an unreachable URL, the fallback is always reached, and its `None` becomes `get_content`'s empty-string return.
- The specialised paths already raise, so this closes the last silent one. `_handle_github_raw` re-raises a non-retryable 4xx immediately and re-raises its recorded error once the retry budget is spent, and `_fetch_pdf_bytes` ends with an assertion that an attempt occurred before re-raising `last_error`, which `_handle_pdf` translates through `PdfExtractionError`. `_handle_github_raw` returning `None` (`:244`) is a routing answer for a non-GitHub URL, not a failure.
- `trafilatura` 2.1.0 offers no per-call proxy. `downloads.PROXY_URL = os.environ.get("http_proxy")` executes once at import inside a `SOCKSProxyManager` import guard, and with `socks` absent in this environment `PROXY_URL` is `None`. Under an allowlisting proxy or a default-deny sandbox the fallback therefore contributes nothing — correct behaviour, and precisely why the missing cause matters: a proxy refusal and a genuinely empty page currently produce the same empty result.
- `WebContentService` already records a blank body as a failure rather than a success (`of_failure("the page yielded no extractable text")`, landed in `94ce5523`), and `_serves_no_content` re-fetches a blank cached body once before that rule is applied. That rule is right for a page that was fetched and yielded no text, and wrong for a request that never left the process.
- `_resolve_fresh`'s own docstring already states that "the scraper port documents that it raises on network and HTTP failures", so the coordinator was written against a raise surface the adapter does not honour for the connection path. The raise therefore belongs in the adapter as conformance to a stated contract, not as a new coordinator branch.
- `WebContentFetchError` already exists in `core/domain/models/exceptions.py`, inherits `TeddyError`, and is constructed as `WebContentFetchError(reason, url=url)` by `WebContentService.fetch_one`, whose docstring already promises that raise. A reason raised from the adapter therefore travels two existing surfaces with no new type and no new catch site: `fetch_many` records it and the payload renders `--- FETCH FAILED: <reason> ---`, while `fetch_one` re-raises it, so a blocked single-URL READ fails loudly instead of returning an empty body. That second consequence is the point of the change rather than a regression, which is why the message must read as a sentence an operator can act on.
- `WebSearcherAdapter` is the precedent for a legible cause: a single-query failure re-raises `WebSearchError(f"Failed to execute search: {e}")` instead of returning no results, which is why a blocked search is already diagnosable and a blocked page read is not.

## Scenarios

> As an operator running TeDDy under a sandbox, I want a refused page fetch to name the host and the refusal, so that I can tell a policy denial apart from a page that simply held no text.

```gherkin
Given a proxy that refuses the connection
When a READ fetches https://example.com/page
Then get_content raises WebContentFetchError
And the reason names example.com and the connection failure
```

```gherkin
Given an origin that answers 503 to every user agent
When a READ fetches https://example.com/page
Then get_content raises WebContentFetchError
And the reason names example.com and HTTP 503
```

```gherkin
Given an origin that answers 403 to every user agent
And the trafilatura fallback returns no content
When a READ fetches https://example.com/page
Then get_content raises WebContentFetchError
And the reason names example.com, HTTP 403, and the failed fallback
```

```gherkin
Given an origin that answers 403 to every user agent
And the trafilatura fallback returns HTML
When a READ fetches https://example.com/page
Then get_content returns the extracted text
And no error is raised
```

```gherkin
Given an origin that answers 200 with a body that yields no extractable text
When a READ fetches https://example.com/page
Then get_content returns an empty string
And the coordinator records the page as yielding no extractable text
```

## Edge Cases

- **Most informative cause wins:** If attempts fail for different reasons, then the reason prefers a recorded origin status, then a proxy refusal, then a timeout, then a connection failure, because a status proves the request left the process, a proxy refusal names the operator's own egress layer, and a bare connection failure is the least specific of all.
- **Proxy refusal is named separately:** If every attempt fails at the connection layer while an environment proxy is configured, then the reason states that the proxy refused the request and repeats the underlying exception text, because under a sandbox or allowlisting proxy that refusal is the operator's egress policy at work, and a generic "connection failed" sends them debugging the origin instead of the policy.
- **Timeout is distinct:** A timeout is reported as a timeout, not folded into connection failure, because the operator's remedy differs — a slow origin versus a blocked route.
- **Failure before any connection:** A malformed or unsupported URL raises inside `requests` before a socket is opened, so the reason names the exception type rather than claiming a network refusal.
- **Fallback succeeds:** A `403`/`406` that trafilatura recovers still returns extracted text and raises nothing, because the fallback exists for exactly that case.
- **Retry budget unchanged:** The attempt count, the user-agent rotation order, and the `403`/`406` fallback trigger are untouched; only reporting changes, so no URL costs more requests than it does today.
- **Empty extraction is not a fetch failure:** A fetched page with no extractable text still returns `""`, so the coordinator keeps sole ownership of the "no extractable text" rule and the two causes never collapse into one message.
- **An empty 2xx answer is a fetched page:** If the origin answers 2xx with an empty body, then the rotation stops on that answer and `get_content` returns `""` rather than raising, because the request reached the origin and the absence of text is an extraction outcome; today that empty string is falsy, so the rotation spends the remaining user agents and a fallback fetch on a page that already answered.
- **Specialised paths untouched:** The GitHub raw path still returns `None` for a non-GitHub URL and still raises its recorded status for an exhausted GitHub fetch; the PDF path still raises `PdfExtractionError`.
- **Loopback and conversation hosts:** Unchanged behaviour; a refused `127.0.0.1` target reports a connection failure that names the host, which is correct inside a container where loopback is the container itself.
- **Host first, no secrets:** The reason always begins with the URL's host, because the payload renders the reason alone and the operator correlates that line with a proxy log; userinfo and query strings are stripped so a failure marker never echoes a credential into the session payload.

## Key Unknowns

None. The failing control flow was read at the current revision, the raise target already exists and is already caught downstream, and the reason vocabulary is a presentation decision recorded in Edge Cases and confirmed at the approval gate. Whether both coordinator entry points record the reason is settled by the two coordinator test cases in Deliverables rather than assumed: a red test is the finding, not an unknown.

## Impact

1. `[EXTEND]` `adapters/outbound/web_scraper_adapter.py` — record the cause of every failed attempt instead of discarding it, and raise `WebContentFetchError` naming the host and the most informative cause once every fetch path is exhausted.
2. `[EXTEND]` `core/ports/outbound/web_scraper` — state the raise surface: raises on an unreachable origin, a timeout, an origin status, or exhausted attempts, and returns `""` only for a fetched page with no extractable text.
3. `[EXTEND]` `tests/suites/unit/adapters/outbound/` and `tests/suites/unit/core/services/` — one case per cause, the fallback-recovery case, and one coordinator case per read entry point: `fetch_many` records the reason for the payload marker, and `fetch_one` raises `WebContentFetchError` instead of returning an empty body.
4. `[MIGRATE]` `docs/architecture/adapters/outbound/web_scraper_adapter.md` — record the reason vocabulary and the point where the trafilatura fallback reports rather than swallows.
5. `[PRUNE]` `tests/suites/integration/adapters/outbound/test_web_scraper_resilience.py` — remove the two stale "This test currently fails with …" docstring claims on the 403-fallback and raw-GitHub cases, both of which pass today.

## Deliverables

- [x] **Adapter** — thread the outcome through the user-agent rotation as a small private value that distinguishes an unanswered attempt from an answered one: an unanswered attempt carries a cause category (origin status, proxy refusal, timeout, connection failure) plus the optional status and exception, while an answered attempt stops the rotation even when its body is empty. Prefer the most informative cause when attempts disagree, and raise `WebContentFetchError` with a host-prefixed reason when the primary fetch and the trafilatura fallback both leave the URL unanswered. This deliverable also carries its own per-cause Red tests (connection refusal, proxy refusal, timeout, origin-status 503, mixed causes, fallback recovery, the answered-empty-2xx stop, and the unchanged empty-extraction return), so the adapter is never implemented ahead of its failing cases.
- [x] **Contract** — the `WebScraper` port already declares this raise surface ("Any exception related to network errors or HTTP status codes"), so the adapter is non-conformant rather than the port being silent. Narrow the docstring to name `WebContentFetchError` and the four causes it covers, and state that an empty string means only a fetched page whose extraction produced no text, so `WebContentService._resolve_fresh` and the adapter agree on one split.
- [x] **Coordinator Wiring** — one coordinator case per read entry point asserting the new reason reaches the record: `fetch_many` records it as the failure reason the payload renders, and `fetch_one` raises it. A characterization guard, because the coordinator already records a caught fetch error; it proves the adapter's host-prefixed message survives the coordinator unchanged rather than re-asserting the coordinator's own branches.
- [x] **Migration** — record the reason vocabulary in the adapter component doc and prune the stale resilience-test docstring.

## Implementation Notes

### Adapter — typed fetch outcomes, host-prefixed reasons (2026-12-09)
- `WebScraperAdapter` threads a private `_FetchOutcome` through `_fetch_with_ua`/`_fetch_with_rotation`: `_Answered(body)` stops the rotation at once, even on an empty body, and `_Unanswered(cause, status, exception)` records why one User-Agent attempt stayed unanswered.
- Causes are a `_FetchCause` enum (`ORIGIN_STATUS`, `PROXY_REFUSAL`, `TIMEOUT`, `CONNECTION_FAILURE`, `REQUEST_REJECTED`). `_more_informative` keeps the most informative cause when attempts disagree (origin status > proxy refusal > timeout > connection failure > request rejected).
- `_classify_transport_failure` maps a connection-layer exception to its cause via `isinstance`, collapsing the previously triplicated retry blocks; `ProxyError` is classified before its `ConnectionError` superclass so a proxy refusal is named distinctly. A request that fails before connecting (`MissingSchema`, `InvalidURL`, or any other non-transport fault) is `REQUEST_REJECTED`, whose reason names the exception type rather than claiming a network refusal.
- The fallback is gated by cause: a 403/406 origin answer and every connection-layer cause permit `trafilatura.fetch_url`; any other origin status and a `REQUEST_REJECTED` suppress it, keeping the request count unchanged from before.
- `_unanswered_reason` prefixes the host (`urlsplit(url).hostname`) and `_sanitized_detail`/`_strip_url_secrets` scrub the exception text of the URL's userinfo and query string, so a failure marker never echoes a credential into the session payload.
- Tests live in `tests/suites/unit/adapters/outbound/test_web_scraper_fetch_reasons.py`: connection refusal, proxy refusal, timeout, origin-status 503, mixed causes, fallback recovery, answered-empty-2xx stop, empty-extraction guard, pre-connection (malformed URL) type naming, and credential scrubbing. Hermetic — function fakes on `requests.get`, an injected trafilatura fake, and a one-attempt retry config so no backoff sleeps are ever reached.

### Contract — port states the raise surface and the empty-string split (2026-12-09)
- The `WebScraper.get_content` docstring now names `WebContentFetchError` as the failed-fetch surface, listing the four rotation causes (origin HTTP status, proxy refusal, timeout, connection failure) with the pre-connection case folded in, and states that an empty string means only that a fetched page yielded no extractable text — never a failed fetch.
- This is a docstring-only narrowing: the port already declared "Any exception related to network errors or HTTP status codes", so the adapter was the non-conformant side. The port signature is unchanged, so no caller migrates and `WebContentService._resolve_fresh` (which records an empty body as "the page yielded no extractable text" and a raised exception as a failure) already agrees with the stated split. No coordinator code change was required.
- The specialised PDF path is still truthful: the docstring keeps `PdfExtractionError` for a payload that cannot be parsed, rather than implying `WebContentFetchError` is the only raise.

### Coordinator Wiring — the adapter reason survives both read entry points (2026-12-09)
- Two characterization cases in `tests/suites/unit/core/services/test_web_content_service.py` pin the adapter→coordinator seam: `test_fetch_one_reraises_the_adapter_host_prefixed_reason_verbatim` proves the adapter's host-prefixed `WebContentFetchError` message is re-raised verbatim (with `.url` set) and recorded as the cache failure reason, while `test_fetch_many_records_the_adapter_host_prefixed_reason_verbatim` proves `fetch_many` returns it as the failure outcome the payload's `--- FETCH FAILED: <reason> ---` marker renders.
- No production change was required: `WebContentService._resolve_fresh` already catches a scraper-raised `WebContentFetchError` (a `TeddyError`) and records `str(exc).strip()` as the reason, and `fetch_one` re-raises `WebContentFetchError(record.failure_reason, url=url)`. The host-prefixed message therefore reaches both surfaces unchanged, so the cases pass on first run by design — this is a characterization guard against regression, not a new-behaviour Red.
- The representative reason is the exact proxy-refusal shape the adapter builds — `example.com: the proxy refused the request (ProxyError: …)` — so the assertion proves punctuation and parenthesised detail survive `CachedWebContent.of_failure`'s single-line collapse.

### Migration — as-built docs and stale-prose prune (2026-12-09)
- `docs/architecture/adapters/outbound/web_scraper_adapter.md` now records the reason vocabulary and the fallback-reporting point: the `trafilatura_fallback_gated_by_cause` invariant replaces the pre-fix "returns no content" wording, and two new invariants (`answered_stops_rotation`, `host_prefixed_reason`) state the answered-2xx stop and the host-prefixed, most-informative-cause reason with credential scrubbing. `WebContentFetchError` is named in Data Contracts and the `get_content` Exceptions, the empty-string postcondition is stated, and the internal-helper map now names the typed-outcome helpers (`_FetchOutcome`, `_classify_transport_failure`, `_suppresses_fallback`, `_unanswered_reason`, `_sanitized_detail`, `_strip_url_secrets`).
- `docs/architecture/core/ports/outbound/web_scraper.md` was synced as part of the same As-Built pass: `fail_loud_on_error` now names `WebContentFetchError` and the four causes, a new `empty_means_no_text` invariant records the split the slice establishes, and the `get_content` operation names both raise types plus the empty-string postcondition. `WebContentService` needed no edit — its `tolerated_failure_never_interrupts` and `fetch_one` exception note still describe the post-fix behaviour.
- The two "This test currently fails with …" docstring claims in `tests/suites/integration/adapters/outbound/test_web_scraper_resilience.py` are pruned; the tests have passed since the fallback and raw-GitHub paths worked, so the claims were stale prose rather than a coverage gap.
- Documentation-only plus docstring-prune: no behavioural change, verified by the full suite staying green immediately before the commit.

## Verification

1. **A proxy refusal names the host and the proxy:**
   Run
   `HTTP_PROXY=http://127.0.0.1:9 HTTPS_PROXY=http://127.0.0.1:9 uv run python -c "from teddy_executor.adapters.outbound.web_scraper_adapter import WebScraperAdapter; WebScraperAdapter().get_content('https://example.com')"`
   Verify it raises `WebContentFetchError` whose message begins with `example.com` and states that the proxy refused the request, which is what a closed port 9 produces.
2. **Direct egress still works:**
   Run the same command without the proxy variables.
   Verify it returns page content and raises nothing.
3. **A fetched but empty page is still empty:**
   Serve a bare `<html><body></body></html>` from `uv run python -m http.server 8000` and fetch it through the adapter.
   Verify it returns `""` and raises nothing, so the coordinator's "no extractable text" rule still owns that outcome.
4. **Nothing else regressed:**
   Run `make test`.
   Verify the suite is green, including the existing resilience and contract cases.
