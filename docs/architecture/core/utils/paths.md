# Component Design: Shared Path Utilities
- **Status:** Implemented
- **Classification:** Core Utility
- **Source:** [`src/teddy_executor/core/utils/paths.py`](/src/teddy_executor/core/utils/paths.py)

## Purpose
A stateless module of pure helpers shared across the parser, the validation rules, the session services, the session CLI handlers, and the prompt resolvers. It single-sources the resource-path normalization pipeline, the rule that a pre-authored Markdown prompt wins over a stale sibling with the same stem, the casefolded-stem lookup that resolves one agent's prompt file, and the portable-path-segment rule that decides whether a string can become a session folder fragment.

## Consumers
- [`Context Path Utilities`](./context_paths.md): Delegates to `normalize_resource_path`, so an exclusion and the path it subtracts are compared after the same normalization.
- [`Parser Infrastructure`](../../core/services/parser_infrastructure.md): Imports `strip_format_characters` and applies it in both path normalizers.
- [`Plan Validator`](../../core/services/plan_validator.md): Reaches `normalize_resource_path` through the validation helpers, which compare a plan resource against the session and turn context lists.
- [`Session Service`](../../core/services/session_service.md): Delegates resource extraction to `normalize_resource_path` and delegates session-fragment validation to `validate_session_segment`.
- [`Session CLI Handlers`](../../adapters/inbound/session_cli_handlers.md): Calls `validate_session_segment` on a typed name before the opening prompt, so an unusable name is rejected before the operator is asked anything.
- [`Session Pruning Service`](../../core/services/session_pruning_service.md): Normalizes persisted resource paths before comparison.
- [`Prompt Manager`](../../core/services/prompt_manager.md): Delegates its prompt-file stem filter to `match_prompt_stem`, so the session-root lookup applies one casefolded rule.
- [`prompts`](/src/teddy_executor/prompts.py): Delegates the same filter for the bundled `.teddy/prompts/` search, keeping its own `is_file()` guard because the helper compares stems without stat-ing its entries.
- [TextualPlanReviewer](../../adapters/inbound/textual_plan_reviewer.md): Resolves the persona leaf's session prompt file after matching stems casefolded.

## Dependencies
- [`Domain Exceptions`](../domain/exceptions.md): Supplies `InvalidSessionNameError`, the one rejection type the segment rule raises. It is a core-internal import rather than an injected port, `exceptions.py` imports only `typing`, and everything else this module uses comes from the standard library (`re`, `unicodedata`, `pathlib`, `typing`), so no cycle exists and nothing here needs substituting in a test.

## Class Invariants
- `stateless_pure_functions`: Every helper is a pure function of its arguments.
- `single_normalization_pipeline`: Markdown-link extraction, backslash conversion, the exact `./` prefix strip, the leading-slash strip, and format-character scrubbing run in one implementation, so consumers cannot drift apart.
- `hidden_file_preservation`: The `./` strip removes an exact two-character prefix only, so a leading dot on a hidden file survives.
- `format_character_scrubbing`: Invisible format characters are removed before any other step, so a path never names a different file than the one it displays. U+200C and U+200D stay because they shape adjacent glyphs.
- `markdown_prompt_precedence`: A `.md` candidate wins over every other extension with the same stem, regardless of directory listing order.
- `casefolded_stem_match`: A candidate matches an agent when its file stem equals the agent name casefolded, so a session that recorded `developer.md` is found from the displayed `Developer`, and a capitalized guess never stands in for the file that is actually there.
- `portable_segment_rule`: Exactly one helper decides whether a string can serve as a single portable path segment; no caller restates the checks, so the pre-prompt check and `create_session` cannot drift apart.
- `sorted_first_hostile_reason`: The hostile character named in a rejection is the sorted-first one, never set-iteration order, so the same fragment always reports the same reason.

## Inbound Ports
None — this module is an internal helper surface.

## Outbound Ports
None — the module declares no injected dependencies.

## Data Contracts
- **Normalized resource path**: A POSIX-style string with no leading slash, no exact `./` prefix, no invisible format characters, and a preserved leading dot.
- **Prompt candidate**: Any value convertible to `Path`, returned unchanged from the input iterable.
- **Prompt stem match**: The matching candidate, returned unchanged from the input iterable, or `None` when no stem matches.
- **Portable path segment**: A non-empty string with no `..` traversal, no character from `/\<>:"|?*`, no ASCII control or DEL, and no trailing dot or space — the shape a session folder fragment must have on every platform.
- **Rejection reason vocabulary** (`str` constants): `must not be empty or whitespace-only`, `must not contain a path traversal segment`, `must not contain <char>`, `must not contain control characters`, and `must not end with a dot or a space`. The reasons are an observed contract, so each is asserted verbatim.

## Operations

### `strip_format_characters(value) -> str`
- **Preconditions:** None.
- **Postconditions:** Returns the input without any Unicode `Cf` (format) codepoint except U+200C and U+200D, which shape adjacent glyphs.

### `normalize_resource_path(resource_str) -> str`
- **Preconditions:** None.
- **Postconditions:** Returns the Markdown-link target when the input is a link, otherwise the trimmed raw path. Both branches are scrubbed, slash-normalized, stripped of an exact `./` prefix, and stripped of a leading slash.

### `prefer_markdown(candidates) -> Optional[str | Path]`
- **Preconditions:** None.
- **Postconditions:** Returns the first candidate whose suffix is `.md`, else the first candidate, else `None` for an empty iterable.

### `match_prompt_stem(candidates, agent_name) -> Optional[str | Path]`
- **Preconditions:** `candidates` holds the entries a prompt-directory listing returned; `agent_name` names the persona to resolve. Excluding entries that are not files is the caller's job, because the helper compares stems and never stats what it is handed, so a directory sharing an agent's stem would match.
- **Postconditions:** Returns the first candidate whose file stem equals `agent_name` casefolded, then completes through `prefer_markdown`, so a `.md` file wins a shared stem; returns `None` when no stem matches. The comparison is casefolded rather than literal because a caller building `<Agent>.md` from a display name would be answered by a case-insensitive filesystem rather than by this rule.
- **Exceptions:** None.

### `validate_session_segment(fragment) -> str`
- **Preconditions:** None. The helper validates rather than asserts, so an unusable fragment produces a typed rejection instead of a contract assertion that `python -O` would strip.
- **Postconditions:** Returns `fragment` unchanged when it is exactly one portable path segment, and never re-slugifies it, so a typed `Auth 2.0 Rewrite` survives with its capitals and spaces.
- **Exceptions:**
  - `InvalidSessionNameError`: The fragment is empty or whitespace-only, carries `..`, contains a path-hostile character or a control character, or ends with a dot or a space — reported in that fixed order, with a hostile character named in sorted order.
