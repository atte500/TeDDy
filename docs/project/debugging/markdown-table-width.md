# Bug: A wide Markdown table lays out at the pinned prose width and soft-wraps mid-cell
- **Status:** Resolved
- **Milestone:** None (ad-hoc)
- **Vertical Slice:** None
- **Specs:** None

## Symptoms
Expected: a Markdown table inside a Message body renders within the terminal width, so its columns stay aligned and its border rows never break.

Actual (user report): a wide table is laid out at the pinned prose width and sized to its content, so a narrow terminal soft-wraps the over-long border and cell lines mid-cell and the table's geometry collapses.

Minimal reproduction: `spikes/debug/markdown-table-width/01-table-width-mre.py` renders a four-column table through `render_message_body` at console widths 80 and 40. At 80 it reports `max_len=161`, `over_width_lines=6`, `border_lines_over_width=1`; laying the same Markdown out at `console.width` fits it (`max_len=79`), and at width 40 Rich crops the unbreakable cells (`message…`, `Behavio…`).

## Context & Scope
### Regressing Delta
`37c70faa` (`fix(message-rendering): keep Message prose reflowable on terminal resize`) introduced `PROSE_RENDER_WIDTH = 10_000` in `src/teddy_executor/core/utils/message_renderer.py` and applied it through `console.options.update(max_width=PROSE_RENDER_WIDTH)` in `_emit_prose`. Before that commit the prose block was laid out at `console.width`, so a table was fitted to the terminal. The pin that made prose reflowable also gave every width-filling block element a 10,000-column budget, so a table sizes to its content instead of the terminal.

### Environmental Triggers
Any terminal narrower than the table's natural content width. The renderer never reads `console.width` on the prose path, so only the terminal's soft-wrap of the emitted over-long lines varies between hosts.

### Ruled Out
- Textual TUI rationale pane: re-lays-out its Markdown natively and is not the Message body surface.
- Fenced code blocks: already split out and emitted verbatim with `soft_wrap=True`, so a fence line is never re-laid-out.
- The thematic-break collapse: it matches a run of `-`, while a table header rule is a run of `─`, so it neither fires on nor masks the table.
- A pinned `Console(width=...)`: none exists in `src/`; the width comes from the terminal.

## Diagnostic Analysis
### Causal Model
`render_message_body` splits a body into prose and fenced segments and routes each prose block to `_emit_prose`. That function renders the block with `console.render_lines(Markdown(content), options=console.options.update(max_width=PROSE_RENDER_WIDTH), pad=False)` and re-emits the resulting lines as one `soft_wrap=True` segment stream. A Markdown table is a width-filling block element: Rich's `TableElement.__rich_console__` builds a `Table(box=box.SIMPLE, pad_edge=False, style="markdown.table.border", show_edge=True, collapse_padding=True)` and yields it, and `Table` sizes its columns to their content up to `options.max_width`. Because that budget is 10,000, a table whose content spans 161 columns is emitted at 161 columns rather than fitted to the 80-column terminal; `soft_wrap=True` then forbids Rich from clamping it, and the terminal soft-wraps the over-long lines at the viewport edge, mid-cell. The renderer is deterministic; the broken geometry is the terminal's fold of a line the renderer never bounded.

Rich dispatches a Markdown element by its raw `markdown_it` token type (`element_class = self.elements.get(token.type)`), so the two budgets can be separated at the block level: prose keeps the unbounded pin, while the `table_open` element is overridden to fit the table to `console.width` minus the gutter the enclosing container already consumed. At top level the consumed gutter is zero, so the formula is exactly the console width.

### Discrepancies
- [x] A table inherits the 10,000-column prose pin instead of `console.width` (Resolved: probe `01` measured a 161-column header rule and six over-width lines through production at console width 80, while the same Markdown laid out at `console.width` fit at 79 columns.)
- [x] Is the pin, rather than the table content, what disables fitting? (Resolved: `render_lines` at layout 10,000 emitted 161-column rows at both console widths 80 and 40, while layout `console` fit; Rich's `Table` fits to the `options.max_width` it is rendered with.)
- [x] Whether a render-time table element seam can bound the table to `console.width` while keeping prose at the pinned width (Resolved: Rich dispatches `self.elements.get(token.type)`, and the table is registered under `table_open`, so a `Markdown` subclass overrides it alone. Probe `02` measured the fitted table at 40/80/100 with prose still width-invariant, a collapsed thematic break, intact fences, and Rich's global registry untouched.)
- [x] Is the elements override keyed correctly? (Resolved: the first replica keyed `table`, which nothing consults, so it had zero effect; the installed registry keys the table as `table_open`, and a sentinel under that key renders.)
- [x] A table nested in a container overflows by the container's gutter (Resolved: probe `05` measured `consumed=4` in a blockquote and `3` in a list item at the pin, with plain production overflowing by exactly that amount (81 / 82 at console width 80). The ported element subtracts `PROSE_RENDER_WIDTH - options.max_width` from the console width and fits every shape at widths 80 and 40.)
- [x] At console width 40 Rich crops unbreakable cells (`message…`, `Behavio…`) instead of wrapping them (Resolved: accepted as Rich's standard behaviour for a table narrower than its columns' minimum widths, identical to a plain `Markdown` render at that width. The fix guarantees the table's geometry stays inside the viewport; it does not make every cell fully readable at any width. Surfaced for approval.)

### Investigation History
1. Searched the package for `PROSE_RENDER_WIDTH`; it is defined and consumed only in `core/utils/message_renderer.py`, inside `_emit_prose`.
2. Read `message_renderer.py`, `markdown.py`, the renderer tests, and the prose-reflow structural invariant; the prose path pins `max_width` at 10,000 and re-emits rendered lines with `soft_wrap=True`, and no existing code or test exercises a table.
3. Built `spikes/debug/markdown-table-width/01-table-width-mre.py`; at console width 80 production emitted `max_len=161`, `over_width_lines=6`, `border_lines_over_width=1`, while `render_lines` at layout `console` fit (`max_len=79`), proving the pin disables table fitting. At width 40 the console layout cropped cells with an ellipsis.
4. Dumped the installed Rich `TableElement.__rich_console__`; it constructs a default `Table` and yields it, so the table's width budget is whatever `options.max_width` the enclosing Markdown render received.
5. Dumped Rich 15.0.0's element registry and dispatch: `Markdown.elements` keys the table under the raw token type `table_open` (there is no `table` key), and `__rich_console__` resolves `self.elements.get(token.type)`, so a `Markdown` subclass can override the table element. A sentinel registered under `table` never rendered; the same sentinel under `table_open` did. The first replica keyed the override as `table`, which nothing consults, which is why it had zero effect.
6. Re-keyed `spikes/debug/markdown-table-width/replica_message_renderer.py` as `table_open` and ran `spikes/debug/markdown-table-width/02-fitted-table-replica-mre.py` (23/23 green): the fitted table honours the terminal at 40/80/100 (`rule_len=39/79/99`) while production still emits 161-column rows at 80, prose stays width-invariant so a resize still reflows it, the thematic break still collapses to three dashes, fences stay intact, and Rich's global registry is untouched. The single initial failure was the probe's own over-broad assertion counting deliberately unbounded prose lines, not a fix defect; scoping the assertion to a table-only body resolved it.
7. Measured nested containers with probes `03`–`05`. Probe `03` crashed inside `markdown-it-py` (`IndexError` in its `html_block` rule) on that exact blockquoted fixture and measured nothing; the same shapes parsed cleanly in probes `04` and `05`, so it was a library edge case on one fixture, not a production limitation. Probe `04` showed a blockquote hands the table a budget reduced by 4 columns and a list item by 3, and that plain production overflows by exactly that gutter. Probe `04`'s `min` arm was mis-wired (its subclass chained into the indent-aware implementation and re-fitted to one column); probe `05` re-measured all strategies from one neutral base: `min(budget, console.width)` still overflows by the gutter, while `console.width - consumed` fits every shape at 80 and 40 (`over=0`). Probes `03` and `04` were throwaway diagnostics: their findings are the paragraphs above, and both were deleted at cleanup, leaving `01` (the defect MRE), `02` (the replica proof) with `replica_message_renderer.py`, and `spikes/debug/markdown-table-width/05-fitting-formula-comparison-probe.py` (the formula selection).
8. Ported `TerminalFittedTableElement` and `TerminalFittedMarkdown` into `src/teddy_executor/core/utils/message_renderer.py`, keyed under `table_open`, with the indent-aware fit, and added seven regression tests in `tests/suites/unit/core/utils/test_message_renderer.py`. The targeted renderer suite passed (28 tests) and the full suite passed (`3240 passed, 5 skipped`).

## Solution
### Root Cause
`_emit_prose` lays every prose block out with `console.render_lines(Markdown(content), options=console.options.update(max_width=PROSE_RENDER_WIDTH))`, where `PROSE_RENDER_WIDTH = 10_000` exists so the terminal, not Rich, performs the only fold. Rich sizes a Markdown table against the `options.max_width` it is rendered with, so the table received that same 10,000-column budget, sized to its content, and — because the rendered lines are re-emitted with `soft_wrap=True` — nothing clamped them. One pin governed prose and width-filling block elements alike, so a narrow terminal soft-wrapped the border and cell lines mid-cell.

The fix separates the two budgets at the block level: prose keeps the unbounded pin so a resize still reflows it, while a table is fitted to the terminal at render time, because a table cannot be reflowed after print without destroying the geometry that carries its meaning. `TerminalFittedMarkdown` registers `TerminalFittedTableElement` under the raw `markdown_it` token type `table_open` (Rich dispatches via `self.elements.get(token.type)`), and the element fits to `console.width - (PROSE_RENDER_WIDTH - options.max_width)` — exactly the console width at top level, and the console width minus the container gutter inside a blockquote or list item.

The fix was proven in the sandbox replica (probe `02`, 23/23) with the fit formula selected by measurement (probe `05`), then applied directly to `src/` as a small, self-contained change: one production file plus its matching test file, no new architectural boundary, and the full suite green.

Known limitation, surfaced for approval: at a terminal narrower than the table's minimum column widths (for example 40 columns for the four-column fixture), Rich crops long cell text with an ellipsis (`message…`, `Behavio…`). That is Rich's standard behaviour for an unbreakable table and matches what a plain `Markdown` render produces at that width; the fix guarantees the table's geometry stays inside the viewport, not that every cell is fully readable at any width. Deliberate trade: fitting at print time means the table does not reflow on a later resize, which is unavoidable — a reflowed table's borders and aligned columns no longer line up.

### Affected Components
- `src/teddy_executor/core/utils/message_renderer.py`: completed — added `TerminalFittedTableElement` and `TerminalFittedMarkdown`, routed `_emit_prose` through the subclass, and recorded the table exception in the `render_message_body` docstring.
- `src/teddy_executor/adapters/outbound/console_interactor.py` (caller, line 119) and `src/teddy_executor/core/services/session_orchestrator.py` (caller, line 136): unchanged — both gain fitted tables because they call `render_message_body`.
- `tests/suites/unit/core/utils/test_message_renderer.py`: completed — seven regression tests covering the fit at 40/80/100, rule width tracking the terminal, cell-text survival, blockquoted and listed tables, prose reflow beside a table, and the `table_open` wiring.
- `tests/suites/unit/test_message_prose_reflow_invariant.py`: unchanged — it still confines `rich.markdown` imports to the renderer, which is the module where the subclass now lives.
- No shared port, signature, or data contract changed: `render_message_body(body, console)` keeps its signature. No `docs/architecture/core/utils/` page exists because stateless utilities are excluded from the Component Map, so no architecture document needed updating.
