# Component Design: Shared String Utilities
- **Status:** Implemented
- **Classification:** Core Utility
- **Source:** [`src/teddy_executor/core/utils/string.py`](/src/teddy_executor/core/utils/string.py)

## Purpose
A stateless module of pure string helpers shared by the inbound CLI, the outbound adapters, and the core services. It single-sources agent-name canonicalisation, message-to-slug derivation, action-aware output truncation, and `Lines`-range extraction.

## Consumers
- [`Session CLI Handlers`](../../adapters/inbound/session_cli_handlers.md): Derives the session folder fragment through `slugify` and canonicalises the agent name rendered and persisted.
- [`Local Agent Catalog`](../../adapters/outbound/local_agent_catalog.md): Canonicalises and de-duplicates every discovered persona through `canonical_agent_name`.
- [`ShellAdapter`](../../adapters/outbound/shell_adapter.md): Caps both stdout and a command's displayed body through `truncate_lines`.
- [`LocalFileSystemAdapter`](../../adapters/outbound/local_file_system_adapter.md): Caps a READ result through `truncate_lines`.
- [`ContextService`](../services/context_service.md): Caps context bodies head-first through `truncate_lines`.
- [`ActionFactory`](../services/action_factory.md): Serves a READ `Lines` specification through `extract_lines_range`.
- [`SessionService`](../services/session_service.md): Canonicalises the agent name written to turn metadata.
- `adapters/inbound/textual_plan_reviewer_widgets.py` and `adapters/inbound/textual_plan_reviewer_previews.py`: Canonicalise the persona shown in the reviewer.
- `core/utils/pdf.py`: Caps extracted PDF text through `truncate_lines`.

## Dependencies
None. The module imports only the standard library (`re`).

## Class Invariants
- `stateless_pure_functions`: Every helper is a pure function of its arguments; the module holds no state beyond the `STOPWORDS` table.
- `slug_whole_word_cap`: The 40-character budget is spent on whole words, so a word that would overflow is dropped rather than cut, and a slug never ends mid-word.
- `slug_digit_retention`: Digit-bearing words survive the stopword filter, so versions and issue numbers stay in the slug (`Fix bug 42 in the parser` → `fix-bug-42-parser`), while punctuation still splits words (`Feature 2.0 release` → `feature-2-0-release`).
- `slug_stopword_scope`: Only exact lowercase matches in `STOPWORDS` are dropped, evaluated after lowercasing and apostrophe removal; a stopword-only message yields `""` and the caller owns the fallback.
- `truncation_hint_single_source`: A dynamic hint always comes from `get_truncation_hint`, never from a caller-built string, so every surface names the same escape hatch.
- `truncation_noop_below_limit`: Content at or under the limit, empty content, and a non-positive limit all return the input unchanged.
- `lines_spec_never_raises`: A malformed `Lines` specification degrades to the full content instead of failing the READ.

## Inbound Ports
None — this module is an internal helper surface.

## Outbound Ports
None — the module declares no injected dependencies.

## Data Contracts
- **`STOPWORDS`** (`set[str]`): The stopword table applied by `slugify`; membership is an exact lowercase match.
- **Truncation direction** (`str`): `"head"` preserves the first `max_lines`, `"tail"` the last.
- **`action_type`** (`str | None`): `"execute"` and `"read"` (case-insensitive) select an action-specific hint; any other value falls back to the generic wording.
- **`lines_spec`** (`str`): `"start-end"`, `"-end"`, `"start-"`, or a bare line number `"5"`, all 1-indexed and inclusive; anything else means "return everything".

## Operations

### `canonical_agent_name(agent) -> str`
- **Preconditions:** None.
- **Postconditions:** Returns the first-letter-uppercase, remainder-lowercase form (`PATHFINDER` → `Pathfinder`, `DeVeLoPeR` → `Developer`), the single casing used by the CLI banner, the planning header and `meta.yaml`.
- **Exceptions:** None.

### `slugify(text, max_length=40) -> str`
- **Preconditions:** None.
- **Postconditions:** Returns the lowercased text with apostrophes removed, split on `[^a-z0-9]+`, stopwords dropped, and the surviving words — digit-bearing ones included — joined by `-` while the whole-word budget allows. Returns `""` when nothing survives.
- **Exceptions:** None.

### `truncate_lines(content, max_lines, direction="tail", hint="", action_type=None) -> str`
- **Preconditions:** `direction` is `"head"` or `"tail"`.
- **Postconditions:** Returns at most `max_lines` lines, preserving the requested end and carrying the hint before the tail or after the head; an `action_type` replaces `hint` with `get_truncation_hint` output. Empty content or `max_lines <= 0` returns the input unchanged.
- **Exceptions:**
  - `ValueError`: `direction` is neither `"head"` nor `"tail"` — a caller programming error, not a domain rejection.

### `get_truncation_hint(action_type, max_lines, total_lines) -> str`
- **Preconditions:** None.
- **Postconditions:** Returns a non-empty hint: the `execute` wording points at raising the `Tail` parameter, the `read` wording at `Lines` ranges, and any other action type gets the generic `Showing X of Y lines` wording.
- **Exceptions:** None.

### `extract_lines_range(content, lines_spec) -> str`
- **Preconditions:** None; `lines_spec` may be `None` or malformed.
- **Postconditions:** Returns the requested 1-indexed inclusive slice, clamped to the available lines; a start line past the end yields `""`, empty content yields `""`, and a missing or unparseable specification yields the full content.
- **Exceptions:** None.
