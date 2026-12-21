# Component Design: WebContentService
- **Status:** Implemented
- **Classification:** Core Service
- **Source:** [`src/teddy_executor/core/services/web_content_service.py`](/src/teddy_executor/core/services/web_content_service.py)

## Purpose
Owns the single cached-fetch workflow behind every surface that reads a remote resource, so context assembly, a READ on a URL, and the plan reviewer's preview share one cache and one truncation rule instead of three near-copies.

## Consumers
- [`ContextService`](./context_service.md): Resolves a payload's URL scope through the batch operation, verbatim, and renders a recorded failure's reason in the payload.
- [`ActionFactory`](./action_factory.md): Builds the READ-on-URL wrapper around the single operation, capped.
- [TextualPlanReviewer](../../adapters/inbound/textual_plan_reviewer.md): Serves a READ URL preview and a remote-URL context row's preview through the single operation.

## Dependencies
- [`IWebScraper`](../ports/outbound/web_scraper.md): Fetches a URL's structured outcome through `fetch_outcome`, which sniffs the raw bytes before extraction, so a fetched image arrives as an image outcome and a text page arrives as a verbatim body with no truncation flag.
- [`IWebContentCache`](../ports/outbound/web_content_cache.md): Loads and merges the session map.
- [`IConfigService`](../ports/outbound/config_service.md): Optional handle resolving `read.max_lines`; a `None` handle falls back to the schema default.

## Class Invariants
- `store_verbatim_return_capped`: Every fetch asks the scraper for the untruncated outcome, merges a body or an image unchanged, and caps only a body handed back to a caller who requested a capped read. A stored body is therefore never shorter than what a later payload embeds.
- `image_passes_through`: A fresh image outcome is merged and returned unchanged through `fetch_many`, so context assembly receives its media type and payload, while `fetch_one` renders the same outcome as its one-line reference line so the `str` consumers (`WebReadAction` and the reviewer preview) never see the structured record. An image record is never treated as a blank body, so a cached image is served without a refetch instead of healing every turn.
- `announced_cap`: The cap goes through the shared `truncate_lines` helper with `action_type="read"`, so a capped remote read carries the same notice a long local file receives.
- `one_load_per_batch`: The batch operation reads the session map once and reuses it, so a fifty-URL payload costs one parse rather than fifty.
- `every_outcome_persisted`: Every fetch outcome is merged, a body and a recorded failure alike, so assembly pays for a dead URL once and every later payload still states its reason. An explicit single read re-attempts a recorded failure exactly once so a transient failure can heal, while assembly never retries.
- `tolerated_failure_never_interrupts`: A fetch that raises becomes a failure record carrying the exception summary and is logged below the console threshold with no traceback attached, so the turn continues and the payload becomes the surface that states the cause. Only a failed single read raises, and only after its one fresh attempt; assembly never raises.
- `one_fetch_per_url_per_batch`: A URL listed twice in a batch is fetched once and both scopes render from the merged result.
- `parallel_misses`: Uncached URLs are fetched concurrently with a bounded worker count, while cached ones are served without touching the scraper.
- `absent_session_uncached`: A `None` session root runs every fetch uncached and creates no file.
- `tolerated_cache_write_failure`: A `WebContentCacheError` raised during a merge is caught as that specific type, logged with the session root, and the freshly fetched body is still returned, because losing a completed fetch to a cache write failure is the worse outcome.

## Inbound Ports
None — this is a core service invoked directly by its three consumers, which own their own inbound ports.

## Outbound Ports
- **`IWebScraper`**, **`IWebContentCache`**: The fetch and store ports this service orchestrates.
- **`IConfigService`**: Optional handle resolving the `read.max_lines` budget for a capped read.

## Data Contracts
- **Batch result:** `dict[str, CachedWebContent]` mapping each requested URL to its fetch outcome record: the verbatim body of a successfully fetched text page, the single-line reason a fetch failed, or, for a fetched image, its sniffed media type and raw payload. Each consumer projects the outcome it needs, so a reason can never be read as fetched content and an image's bytes reach the request builder unchanged.
- **Capped result:** `str` — the body truncated at `read.max_lines` through the announced helper when the caller asked for a capped read.

## Operations

### `fetch_one(url: str, *, session_root: Optional[str] = None, truncate: bool = True) -> str`
- **Preconditions:** `url` is a well-formed absolute URL.
- **Postconditions:** Returns the cached body when the session map holds a body for the URL, and renders a cached image outcome as its one-line reference line with no refetch. A recorded failure, a recorded blank body, and a fully absent record all count as a miss: the URL is fetched once, the fresh outcome replaces the recorded entry, and the value is returned — a body capped at `read.max_lines` with the announced notice when `truncate` is `True` (verbatim otherwise), an image as its reference line. A fresh outcome is always merged — body, image, or failure — so a retry that fails again re-records the new reason and never leaves a stale cause. Assembly is a different surface and never re-fetches a dead URL.
- **Exceptions:**
  - `WebContentFetchError`: This attempt yielded no content, whether the URL stayed dead across the retry or a blank extraction carried over. The message states the reason this attempt recorded, so it surfaces on the report's **Details:** line instead of hiding behind a success-shaped value.
  - The scraper's own content error is captured into a failure record by the fresh attempt and surfaces as the `WebContentFetchError` above; it never escapes the coordinator raw.
  - `WebContentCacheError` is never propagated; it degrades to the fetched body per `tolerated_cache_write_failure`.

### `fetch_many(urls: Sequence[str], *, session_root: Optional[str] = None) -> dict[str, CachedWebContent]`
- **Preconditions:** `urls` holds absolute URLs; duplicates are allowed.
- **Postconditions:** Returns one outcome record per distinct URL. Cached records are served from a single map load with no network attempt, misses are fetched concurrently and untruncated, and every outcome — body, image, or failure — is merged in one call. No body is capped, because assembly embeds cached content verbatim; an image outcome is returned unchanged so its bytes reach the request builder.
- **Exceptions:** None. A per-URL fetch failure becomes a failure record the caller renders, not an error that aborts the payload.
