# Component Design: WebContentCacheAdapter
- **Status:** Implemented
- **Classification:** Outbound Adapter
- **Source:** [`src/teddy_executor/adapters/outbound/web_content_cache_adapter.py`](/src/teddy_executor/adapters/outbound/web_content_cache_adapter.py)

## Purpose
Implements [`IWebContentCache`](../../core/ports/outbound/web_content_cache.md) on the local filesystem, owning the session cache file's name, shape, atomic write, and merge lock so no core component knows how the cache is persisted.

## Consumers
- [`WebContentService`](../../core/services/web_content_service.md): The only caller.
- [Composition Root](/src/teddy_executor/registries/infrastructure.py): Registers the adapter beside the web scraper whose fetches it stores.

## Dependencies
None — the adapter reads and writes the local filesystem directly and injects no port.

## Class Invariants
- `single_owner_of_format`: The cache filename literal and the URL-to-record JSON shape live here and in this component's tests, nowhere else.
- `atomic_write`: A merge writes a temporary sibling and replaces the cache file, so a crash mid-write never leaves partial JSON behind.
- `locked_merge`: A merge re-reads the on-disk map and writes it back under one process-wide lock, so two concurrent fetches cannot drop each other's entry. The lock is shared across instances because the therefore-stateless adapter is registered transient.
- `legacy_string_reads_as_body`: A bare string value is decoded as a body, so a cache written before outcome records existed keeps working instead of costing a refetch.
- `tolerant_load`: A missing file, unparseable JSON, a non-mapping document root, one non-string key, and one malformed entry each read as an empty map. Damage is all-or-nothing: one unreadable entry leaves no trustworthy map, so the whole session reads as empty rather than as partially cached.
- `stated_failure_required`: A failure entry must carry a non-blank string reason. A missing or blank one states no outcome, so it counts as damage rather than reaching `CachedWebContent.of_failure`'s assertion.
- `image_round_trips_as_base64`: An image outcome persists as a single-key `{"image": {"media_type": ..., "payload": ...}}` record with the raw bytes base64-encoded, and reads back to the same media type and payload, so a fetched remote image is served from cache without a refetch. A record with a blank media type, a non-string payload, a payload that will not decode, or one that decodes empty is damage, so the all-or-nothing load reads the damaged entry as an empty map rather than as an image carrying no inspectable bytes.
- `absent_session_noop`: A `None` session root reads as empty and writes nothing, so neither a directory nor a file is created for a session-agnostic export.
- `no_ttl`: Entries never expire; the cache lives for the session and is discarded with it.

## Inbound Ports
None — this is an outbound (driven) adapter.

## Outbound Ports
- **`IWebContentCache`**: The port this adapter implements.

## Data Contracts
- **`.web_cache.json`**: A flat JSON object at `<session_root>/.web_cache.json` mapping each URL to a single-key outcome object — `{"body": <untruncated text>}` for a successfully fetched text page, `{"failure": <single-line reason>}` for a failed fetch, and `{"image": {"media_type": <sniffed media type>, "payload": <base64 raw bytes>}}` for a fetched image — written UTF-8 with no newline translation. A bare string value is still read as a body, so a cache written before records existed survives the upgrade instead of being discarded mid-session. An image record whose payload will not base64-decode, or whose media type is blank, reads as damage rather than as an outcome carrying no inspectable image.
- **`WebContentCacheError`**: Raised when a merge cannot be written, naming the session root. Inherits from `TeddyError`, so the coordinator catches this specific type rather than a bare exception.

## Operations

### `load_entries(session_root: Optional[str]) -> dict[str, CachedWebContent]`
- **Preconditions:** `session_root` is a session directory path, or `None`.
- **Postconditions:** Returns the parsed URL-keyed outcome map. Each stored value is decoded as a record, and a bare string is decoded as a body for a cache written before records existed. Every tolerated-damage case yields an empty map and raises nothing.
- **Exceptions:** None.

### `merge_entries(session_root: Optional[str], entries: Mapping[str, CachedWebContent]) -> None`
- **Preconditions:** Each entry states exactly one outcome; a body is untruncated and a failure reason is non-blank.
- **Postconditions:** The cache directory is created when absent, the existing map is re-read under the merge lock, the supplied entries are layered over it, and the result replaces the file atomically. A `None` root returns without touching the disk.
- **Exceptions:**
  - `WebContentCacheError`: The directory could not be created or the file could not be replaced. The previous cache file is left intact.
