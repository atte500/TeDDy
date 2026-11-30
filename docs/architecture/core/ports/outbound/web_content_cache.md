# Component Design: WebContentCache
- **Status:** Implemented
- **Classification:** Core Outbound Port
- **Source:** [`src/teddy_executor/core/ports/outbound/web_content_cache.py`](/src/teddy_executor/core/ports/outbound/web_content_cache.py)

## Purpose
Defines the outbound port for the session-scoped store of fetched remote content, so the one cache behind every fetch surface is a contract rather than a private detail of a core service.

## Consumers
- [`WebContentService`](../../services/web_content_service.md): Loads the session map once per assembly, serves a stored record verbatim, and merges every fresh outcome, a body or a recorded failure alike.

## Dependencies
None — this port declares no injected dependencies.

## Class Invariants
- `url_keyed`: An entry is keyed by its absolute URL alone, so the same URL in two scopes costs one fetch and renders in both.
- `untruncated_bodies`: A stored body is the fetch's full text, never a capped preview, because context assembly embeds cached content verbatim.
- `one_record_per_outcome`: Every resolved URL is stored as one record stating either its body or the reason it could not be fetched, so an absent entry means "not fetched yet" and can never mean "fetch failed". A recorded failure keeps its reason reachable on every later read instead of costing another network attempt.
- `empty_body_is_a_fact`: An empty string is a stored body produced by a successful response with no extractable text, and is distinct from an absent entry.
- `absent_session_disables_cache`: A `None` session root reads as an empty map and accepts no merge, so a session-agnostic export neither reads nor creates cache state.
- `tolerant_load`: A missing file, an unparseable file, and one malformed entry each read as an empty map, because cache damage must never block a turn.
- `runtime_checkable`: The protocol supports `isinstance` checks.

## Inbound Ports
None — this is an outbound (driven) port.

## Outbound Ports
- **`WebContentCache`**: The driven contract consumed by `WebContentService` and implemented by the `WebContentCacheAdapter`.

## Data Contracts
- **Cache map:** `dict[str, CachedWebContent]` mapping an absolute URL to its fetch outcome record for one session: the untruncated extracted body of a successful fetch, or the single-line reason a failed one could not be fetched.
- **`WebContentCacheError`** (`teddy_executor.core.domain.models.exceptions`): Raised when a merge cannot be persisted, carrying the session root that failed. Inherits from `TeddyError` so the coordinator can catch this specific failure and keep the fetched body.

## Operations

### `load_entries(session_root: Optional[str]) -> dict[str, CachedWebContent]`
- **Preconditions:** `session_root` is a session directory path, or `None` when no session is in scope.
- **Postconditions:** Returns every URL-keyed outcome stored for that session, bodies and recorded failures alike. A `None` root, an absent file, an unparseable file, and a map holding one non-string key or one malformed entry each yield an empty map.
- **Exceptions:** None. A damaged cache degrades to empty so the fetch proceeds rather than blocking the turn.

### `merge_entries(session_root: Optional[str], entries: Mapping[str, CachedWebContent]) -> None`
- **Preconditions:** Each entry states exactly one outcome; a body is untruncated and a failure reason is non-blank.
- **Postconditions:** Each supplied URL is written into the session map, entries it does not name survive, and the file is replaced atomically. A `None` root writes nothing.
- **Exceptions:**
  - `WebContentCacheError`: The merge could not be persisted. The on-disk map is left as it was rather than partially written.
