# Component Design: WebScraperAdapter
- **Status:** Implemented
- **Classification:** Outbound Adapter
- **Source:** [`src/teddy_executor/adapters/outbound/web_scraper_adapter.py`](/src/teddy_executor/adapters/outbound/web_scraper_adapter.py)

## Purpose
Implements the `WebScraper` outbound port. It fetches a URL and converts the response to Markdown, recognizing a fetched image by its magic bytes before any extraction, with dedicated paths for PDF text extraction and for GitHub raw content and issue or pull-request conversations.

## Consumers
- [`WebContentService`](../../core/services/web_content_service.md): The only caller. It owns the session cache, the fetch concurrency, and the `read.max_lines` cap, and reaches this adapter for the verbatim extracted body alone.

## Dependencies
- [`IConfigService`](../../core/ports/outbound/config_service.md): Optional; reads `research.max_scraper_retries` to bound every retry loop. The `read.max_lines` cap is not resolved here.
- [`IPdfExtractor`](../../core/ports/outbound/pdf_extractor.md): Optional; turns a fetched PDF payload into text for the PDF branch.
- **`requests`** (external): Performs the HTTP fetch; imported lazily inside each fetch helper.
- **`trafilatura`** (external): Extracts main content to Markdown and supplies a fallback fetcher; imported lazily.
- **`BeautifulSoup`** (external): Parses GitHub HTML for the conversation fallback; imported lazily.
- **`suppressed_logging`** (`teddy_executor.adapters.outbound.suppressed_logging`): Silences third-party logs during a fetch through a counted, thread-safe scope.
- **`core.utils.images` helpers** (`sniff_media_type`, `is_animated_gif`, `build_image_attachment`, `image_reference_line`): Classify a fetched image's bytes and render its reference line, so `fetch_outcome` returns the sniffed media type and `get_content` renders the image as text.

## Class Invariants
- `lazy_heavy_imports`: `requests`, `trafilatura`, and `BeautifulSoup` load inside the helper that uses them, keeping CLI startup fast.
- `github_raw_bypass`: A raw or blob GitHub URL is returned verbatim and never passes through `trafilatura.extract`.
- `concurrency_safe_logging`: Log suppression uses a counted scope because `get_content` runs concurrently during context assembly.
- `trafilatura_fallback_gated_by_cause`: The adapter calls `trafilatura.fetch_url` only when the rotation stays unanswered for a cause the fallback can recover — a 403/406 origin answer, or a proxy refusal, timeout, or connection failure. Any other origin status and a request rejected before it connected suppress the fallback, so a failed URL is never re-fetched and the request count is unchanged.
- `answered_stops_rotation`: Any 2xx answer stops the User-Agent rotation at once, even when its body is empty, so an answered-but-empty page costs one request rather than a full rotation plus a fallback fetch.
- `host_prefixed_reason`: A URL left unanswered by both the rotation and the fallback raises `WebContentFetchError` whose reason leads with the URL host and names the most informative cause (origin status, then proxy refusal, then timeout, then connection failure, then request rejected), with the exception text scrubbed of the URL's userinfo and query so a failure marker never echoes a credential.
- `pdf_dispatch_first`: A PDF source is handled before the GitHub and rotation paths, so PDF bytes never reach `trafilatura`.
- `pdf_payload_stays_binary`: The PDF branch fetches raw bytes through its own retrying fetch, because every other fetch helper decodes the response to `str`.
- `image_sniffed_before_extraction`: The fetch edge sniffs the raw response bytes by magic signature before any decode or `trafilatura` extraction, because a remote image has no extractable text and the URL may hide its format. A supported signature becomes an image outcome; a multi-frame GIF is rejected asking for a still frame; unsupported or text bytes fall through to the extraction pipeline.
- `get_content_delegation`: `get_content` delegates to `fetch_outcome`, rendering a body outcome as its text and an image outcome as its one-line reference line, so the two `str` consumers (`WebReadAction` and the reviewer preview) never see the structured record.
- `verbatim_bodies`: Every branch returns the fetch's full extracted text and never applies a line cap. `read.max_lines` belongs to `WebContentService`, so a stored body is never shorter than what a later payload embeds and the announced-truncation notice is produced by one owner rather than two.

## Inbound Ports
None — this is an outbound (driven) adapter.

## Outbound Ports
- **`WebScraper`**: The driven contract implemented by this adapter. See the [WebScraper design](../../core/ports/outbound/web_scraper.md).

## Data Contracts
- **Configuration keys:** `research.max_scraper_retries` (int, default 3) bounds the retry loop.
- **`get_content` return:** The page content as Markdown text, the extracted text layer for a PDF source, or the one-line reference line for a fetched image, so the return is always `str`.
- **`fetch_outcome` return:** A `CachedWebContent` record — a body outcome holding the extracted text, or an image outcome holding the sniffed media type and raw payload.
- **`ImageFormatError`** (`TeddyError`): Raised when a fetched multi-frame GIF is rejected asking for a still frame.
- **`PdfExtractionError`** (`TeddyError`): Propagated from `IPdfExtractor` when the fetched PDF cannot be parsed; the adapter names the URL as `source`.
- **`WebContentFetchError`** (`TeddyError`): Raised when the rotation and the trafilatura fallback both leave a URL unanswered; the message leads with the URL host and names the most informative cause, and carries the URL as `url`.

## Operations

### `get_content(url, **_kwargs) -> str`
- **Preconditions:** `url` is a well-formed absolute URL.
- **Postconditions:** Returns the page content as Markdown, untruncated, by delegating to `fetch_outcome`: a body outcome returns its text, an image outcome returns its one-line reference line. A PDF URL is fetched as raw bytes and returned as the extracted text layer. A raw or blob GitHub URL returns verbatim text. A GitHub issue or pull-request URL uses the hybrid JSON-then-HTML extractor. Every other URL uses a rotating User-Agent fetch, then falls back to `trafilatura.fetch_url` when the rotation stays unanswered for a recoverable cause, and converts the result through `trafilatura.extract`. An answered page whose extraction yields no text returns `""`; that empty string means only a fetched page with nothing to extract and never stands in for a failed fetch.
- **Exceptions:**
  - `AssertionError`: A PDF URL is fetched while no `IPdfExtractor` was injected, which is a composition-root defect rather than remote input.
  - `PdfExtractionError`: The fetched PDF lacks the `%PDF` magic bytes, cannot be parsed, is encrypted, or carries no text layer.
  - `ImageFormatError`: The fetched bytes are a multi-frame GIF, rejected asking for a still frame.
  - `WebContentFetchError`: The rotation and the trafilatura fallback both left the URL unanswered. The reason leads with the URL host and names the most informative cause — an origin HTTP status, a proxy refusal, a timeout, or a connection failure; a malformed URL names its own exception type instead of a network fault.
  - `RequestException`: The PDF byte fetch exhausted its retry budget on a transient failure.

### `fetch_outcome(url, **_kwargs) -> CachedWebContent`
- **Preconditions:** `url` is a well-formed absolute URL.
- **Postconditions:** Returns the fetch's structured outcome. When the raw response bytes match a supported image signature, returns an image outcome carrying the sniffed media type and raw payload; otherwise returns a body outcome holding the extracted text, where an answered page with nothing to extract yields `of_body("")`. The raw bytes exist only inside the fetch, so this is the only carrier of an image payload that a reference-line string cannot reconstruct.
- **Exceptions:** Same as `get_content` — `WebContentFetchError` for an unanswered URL, `PdfExtractionError` for an unparseable PDF payload, `ImageFormatError` for a multi-frame GIF, and `RequestException` for an exhausted PDF byte-fetch retry budget.

### Internal helpers
`_handle_pdf` asserts the extractor, fetches bytes, and extracts text. `_fetch_pdf_bytes` retries transient failures on the raw byte fetch. `_render_html_content` holds the GitHub-conversation routing and the `trafilatura` markdown conversion. `_handle_github_raw` rewrites blob URLs and fetches raw content. `_fetch_with_rotation` rotates User-Agents with exponential backoff, stops on an answered response while carrying its body and raw bytes, gates the fallback through `_suppresses_fallback`, and raises `_unanswered_reason` when nothing answers. `_fetch_with_ua` retries transient errors on one User-Agent and returns an answered body-and-bytes pair or a classified failure; `_classify_transport_failure` maps a connection-layer exception to its `_FetchCause`. `_sniff_image_outcome` classifies a response's raw bytes before extraction, returning an image outcome for a supported signature and refusing a multi-frame GIF. `_unanswered_reason` builds the host-prefixed reason through `_sanitized_detail` and `_strip_url_secrets`, which scrub the URL's userinfo and query from the exception text. `_extract_github_conversation` merges JSON hydration data with CSS-scraped comments. `_parse_github_json` and `_scrape_github_html` implement the two GitHub extraction passes. `_max_scraper_retries` resolves the retry budget shared by every fetcher. `_is_retryable_error` classifies 5xx and 429 as transient.
