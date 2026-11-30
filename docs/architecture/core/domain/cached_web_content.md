# Component Design: CachedWebContent
- **Status:** Implemented
- **Classification:** Core Domain
- **Source:** [`src/teddy_executor/core/domain/models/cached_web_content.py`](/src/teddy_executor/core/domain/models/cached_web_content.py)

## Purpose
States the outcome of one remote content fetch as exactly one of a body or a failure reason, so a cached failure can never be mistaken for fetched content and the reason a resource is unavailable survives into the payload.

## Consumers
- [`IWebContentCache`](../ports/outbound/web_content_cache.md): Declares this record as the cache's value type, so every stored entry states an outcome rather than a bare body.
- [`WebContentService`](../services/web_content_service.md): Builds one record per fetch, hands a stored record back verbatim in the batch path, and raises on a failure record in the single-read path.
- [`WebContentCacheAdapter`](../../adapters/outbound/web_content_cache_adapter.md): Encodes each record as its single-key on-disk shape and decodes it back, refusing a blank reason as damage.
- [`ContextService`](../services/context_service.md): Projects a failure record's reason into the payload marker instead of a missing-file marker.

## Dependencies
None — a frozen value object with no injected collaborators.

## Class Invariants
- `exactly_one_outcome`: A record holds a body or a failure reason, never both and never neither, asserted at construction. `of_body` and `of_failure` are the only construction paths.
- `guarded_access`: `body` refuses on a failure record and `failure_reason` refuses on a body record, so misuse is a stated contract violation rather than a `None` flowing into rendered content.
- `empty_body_is_a_body`: The presence test compares against `None`, so a successfully fetched empty body stays a body outcome while a blank reason is refused before a record exists.
- `single_line_reason`: `of_failure` collapses internal line breaks and whitespace, because the payload renders the reason inside one line of a fenced marker.
- `immutable`: A frozen dataclass, so a stored outcome cannot be rewritten in place.

## Inbound Ports
None — a domain value object with no port surface.

## Outbound Ports
None — it depends on nothing.

## Data Contracts
- **`CachedWebContent`**: Holds `_body: Optional[str]` and `_failure_reason: Optional[str]` with exactly one set. Callers read `is_failure: bool`, `body: str`, and `failure_reason: str`, each behind a contract assertion.
- **`WebContentFetchError`** (`teddy_executor.core.domain.models.exceptions`): A `TeddyError` carrying the recorded reason as its message and the `url` it belongs to, raised when a session is asked to resolve a URL it already recorded as unfetchable. Both existing `Failed to fetch URL` translations render its message unchanged, so no call site special-cases it.

## Operations

### `of_body(body: str) -> CachedWebContent`
- **Preconditions:** `body` is the fetched text, which may legitimately be empty.
- **Postconditions:** Returns an immutable body outcome holding the text verbatim.
- **Exceptions:** `AssertionError` when `body` is `None`, stating that a body outcome requires a body value.

### `of_failure(reason: str) -> CachedWebContent`
- **Preconditions:** `reason` names why the fetch failed.
- **Postconditions:** Returns an immutable failure outcome whose reason is collapsed onto a single line.
- **Exceptions:** `AssertionError` when the collapsed reason is blank, stating that a failure outcome requires a stated reason.

### `body -> str`
- **Preconditions:** The record states a body.
- **Postconditions:** Returns the stored body verbatim, an empty one included.
- **Exceptions:** `AssertionError` on a failure record, naming `is_failure` as the check that must run first.

### `failure_reason -> str`
- **Preconditions:** The record states a failure.
- **Postconditions:** Returns the single-line reason.
- **Exceptions:** `AssertionError` on a body record.
