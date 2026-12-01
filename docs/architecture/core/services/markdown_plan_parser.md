# Component Design: MarkdownPlanParser
- **Status:** Implemented
- **Classification:** Core Service
- **Source:** [`src/teddy_executor/core/services/markdown_plan_parser.py`](/src/teddy_executor/core/services/markdown_plan_parser.py)

## Purpose
Implements the `IPlanParser` inbound port. It transforms a Markdown plan string into a valid `Plan` domain object through a strict, single-pass AST traversal that produces high-fidelity structural diagnostics on failure.

## Consumers
- [`ExecutionOrchestrator`](./execution_orchestrator.md): Parses raw plan content before executing an approved plan, consuming the parser only through the `IPlanParser` port.
- [Composition Root](/src/teddy_executor/container.py): Instantiates the parser and injects it as `IPlanParser`.

## Dependencies
- [`parser_infrastructure`](./parser_infrastructure.md): Supplies `_PeekableStream`, `_FencePreProcessor`, the heading normalizer, the AST helpers, and the structural report formatter.
- [`parser_metadata`](./parser_metadata.md): Supplies `parse_plan_metadata` for the top-level metadata list.
- [`action_parser_strategies`](./action_parser_strategies.md): Supplies the CREATE, READ, MOVE, and DELETE strategies reached through the dispatch map.
- [`action_parser_complex`](/src/teddy_executor/core/services/action_parser_complex.py): Supplies the EDIT, EXECUTE, RESEARCH, and MESSAGE strategies.
- `mistletoe` (external): Supplies the AST `Document`; imported lazily inside `parse` to keep CLI startup fast.

## Class Invariants
- `partial_dispatch_map`: `_dispatch_map` routes CREATE, READ, EDIT, EXECUTE, RESEARCH, MOVE, and DELETE; MESSAGE is deliberately absent and is special-cased to a mutual-exclusivity error.
- `strict_top_level_schema`: The document must present an H1 title, a metadata list, an H2 `Rationale`, then an H2 `Action Plan` or `Message`; any deviation raises `InvalidPlanError`.
- `rationale_fence_closure`: An unclosed `## Rationale` fence is reported as that fence, never as the section heading it swallowed. mistletoe records no closing state, so the check measures the source instead of the node: the rationale block is closed when `line_number + 1 + len(content.splitlines())` still lands on an existing line of the normalized plan, because a closed fence leaves a line for its own delimiter while an unclosed one runs through the last line. The check fires only when child `[002]` is the level-two `Rationale` heading and child `[003]` is a `CodeFence`, so a missing rationale heading and an indented `BlockCode` keep their own diagnostics, and it runs before `validate_plan_structure` so the descriptive error preempts the section-heading mismatch. A closed but truncated plan still reports the missing `Action Plan`/`Message` heading; that difference is the discriminator between the two. A fence that does close is measured against the section heading too: when no top-level node carries an `## Action Plan` or `## Message` heading, `_raise_if_rationale_fence_ended_early` names the fence, the line it closed on, and whatever took the heading's place, covering both a fence closed on the next block's delimiter (the heading survives as body text) and one closed before the rationale ended (the heading is stranded outside the schema's reach). The gate is the plan's own missing section heading, so a rationale quoting an example plan inside an inner fence stays valid, and the child count must exceed four, so a closed-but-truncated plan keeps its own diagnostic.
- `mutual_exclusivity`: A document cannot carry both `## Action Plan` and `## Message`.
- `crlf_normalization`: `parse` converts CRLF to LF before the AST is built, so fence content and message sections never carry carriage returns.
- `constructor_holds_no_plan_state`: `parse` keeps no plan state on the instance; the constructor only builds the pre-processor, the valid-action set, and the dispatch map.

## Inbound Ports
- **`IPlanParser`**: Exposes the single `parse(plan_content, plan_path=None)` operation.

## Outbound Ports
None — the parser depends only on internal parser helpers and one lazily imported external library.

## Data Contracts
- **`Plan`** (`teddy_executor.core.domain.models`): The parsed domain object returned by `parse`.
- **`ActionData`** (`teddy_executor.core.domain.models`): The per-action record produced by the dispatch strategies.
- **`InvalidPlanError`** (`teddy_executor.core.ports.inbound.plan_parser`): Carries `offending_nodes` for the structural diagnostic report.
- **`ActionType`** (`teddy_executor.core.domain.models`): Supplies the valid-action set used for heading matching.

## Operations

### `MarkdownPlanParser()`
- **Preconditions:** None.
- **Postconditions:** Builds `_preprocessor`, the `_valid_actions` set from `ActionType`, and the `_dispatch_map`.

### `parse(plan_content, plan_path=None) -> Plan`
- **Preconditions:** `plan_content` is a non-empty string.
- **Postconditions:** Returns a `Plan`. The method normalizes CRLF line endings to LF, trims trailing whitespace, strips any preamble before the first heading marker at line start, normalizes the H1 line, runs the fence pre-processor, builds the AST, reports a `## Rationale` fence that is unclosed or that ended before the plan's section heading, before validating the top-level schema, enforces mutual exclusivity, then parses the `Message` or `Action Plan` section. It strips a trailing paragraph run from an action plan before returning and persisting the plan. A session plan path (`.../.teddy/sessions/...`) sets `is_session` and writes the stripped content back to disk when it differs.
- **Exceptions:**
  - `InvalidPlanError`: Content is empty or violates the schema, mutual exclusivity, or action grammar (carries rendered AST diagnostic).

### Internal helpers
`_normalize_plan_content` converts CRLF to LF, trims trailing whitespace, strips the preamble, and normalizes the H1 title. `_is_session_plan` detects a session path, and `_write_back_session_plan` persists normalized session content. `_parse_strict_top_level` takes the normalized plan text alongside the stream and the document, consumes the title, the metadata list, the rationale, and the section heading, and calls `_raise_if_rationale_fence_is_unclosed` between the title check and the schema validation; that helper measures the source lines and hands a closed fence to `_raise_if_rationale_fence_ended_early`, which names a fence that ended before the plan's section heading. `_validate_mutual_exclusivity` scans the H2 headings. `_parse_section_content` routes to the message or action-plan parser. `_parse_actions` dispatches each action heading and skips inter-action code blocks and thematic breaks. It reports the first line of a trailing paragraph run, so `parse` can truncate the persisted plan. `_raise_structural_error`, `_format_structural_mismatch_msg`, and `_consume_mandatory_node` build the diagnostics.
