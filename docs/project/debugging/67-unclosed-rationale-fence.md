# Bug: An Unclosed Rationale Fence Surfaces as a Generic EOF Structural Error
- **Status:** Resolved
- **Milestone:** Ad-hoc (00)
- **Vertical Slice:** —
- **Specs:** —

## Symptoms

Expected: a plan that opens its `## Rationale` code fence and never closes it reports exactly that — which fence, on which line, and which delimiter would close it.

Actual: the plan reports a schema mismatch at the section heading instead, and its AST block marks the rationale code block as a satisfied position:

~~~~~text
Plan structure is invalid. Expected a Level 2 Heading containing 'Action Plan' or 'Message', but found EOF.
~~~~~

followed by the expected-structure block and this actual-structure block:

~~~~~text
[✓] [000] Heading (Level 1): "Probe Plan"
[✓] [001] List: "Agent: PathfinderPlan Type: DiscoveryStatus: ON-TRACK 🟢"
[✓] [002] Heading (Level 2): "Rationale"
[✓] [003] Code Block (4 tildes): "### Summary"
~~~~~

The `[✓]` on `[003]` is what makes the report actively misleading: it confirms the fence was parsed correctly while naming the missing `## Action Plan` heading as the problem, and the closing hint then advises checking code-block formatting that the AST has just accepted.

Reproduction — parse this document:

~~~~~markdown
# Probe Plan
- **Agent:** Pathfinder
- **Plan Type:** Discovery
- **Status:** ON-TRACK

## Rationale
~~~~
### Summary
Some reasoning.

## Action Plan
### `READ`
- **Resource:** `README.md`
- **Description:** x
~~~~~

A legitimate truncation produces byte-identical output: a plan whose rationale fence is closed but which ends before its `## Action Plan` heading reports the same EOF message with the same `[✓] [003]`. The two situations are indistinguishable to the reader, so the one case an author can fix purely mechanically is the one the report never mentions.

Both shapes are reproduced by `spikes/debug/unclosed-rationale-fence/probe.py`, which also carries a valid control that parses cleanly.

## Context & Scope

### Regressing Delta

None identified, and none is needed to explain the behaviour. The diagnostic is the fixed-index top-level schema working as written: `validate_plan_structure` in `parser_reporting.py` compares document children against `[001] List`, `[002] Heading (Level 2: Rationale)`, `[003] Code Block`, and `[004] Heading (Level 2: Action Plan|Message)`, then reports the first index whose predicate fails. A fenced block closes at a matching delimiter or at end of input, so an unclosed rationale fence absorbs every following line — section heading included — into `[003]`, leaving `[004]` empty and the mismatch reported at the first position with nothing behind it. No commit is implicated, because the behaviour follows from the schema's index arithmetic rather than from a specific change.

### Environmental Triggers

None. The behaviour is platform- and provider-independent: it is produced by the parser from the plan text alone, for any delimiter length and either fence character.

### Ruled Out

- **A doubled `Plan content is invalid: Plan structure is invalid:` prefix.** `parse` re-formats only an `InvalidPlanError` that does not already carry `### Expected Response Structure (MRP) `, and this message does carry it, so the wrapper is skipped and the text renders once.
- **Node-level detection of the unclosed fence.** mistletoe's `CodeFence.read()` (version 1.6.0, with `pyproject.toml` pinning `mistletoe>=1.3.0,<2`) consumes lines until a matching delimiter or end of input and stores only `indentation`, `delimiter`, `info_string`, `language`, and the body. No attribute records whether a closer was found, so a closed and an unclosed rationale code block are identical as nodes apart from the body they swallowed.
- **A document-wide delimiter-parity check as a safe implementation.** It would reject plans the suite already accepts. The reviewer's splitter deliberately tolerates an unclosed inner fence (`FENCED_HEADING_RATIONALES["unclosed"]` in `tests/harness/setup/rationale_scenarios.py`), and `MarkdownPlanBuilder` wraps every rationale in its own fenced block, so any rationale that shows a fenced example is unbalanced in raw text while being entirely valid. The guard must test the rationale's own top-level fence, never the document's delimiter parity.
- **An existing test pinning the current message.** No suite asserts the `found EOF` text, so the wording is free to change without rewriting an expectation.

## Diagnostic Analysis

### Causal Model

Verified. `_parse_strict_top_level` delegates top-level validation to `validate_plan_structure`, which walks a fixed four-entry schema by index and raises on the first mismatch. A fenced block's extent is decided by the delimiter that closes it, and mistletoe discards whether one was found, so an unclosed rationale fence yields a node whose body is the entire remainder of the document and whose type is indistinguishable from a correctly closed one. Position `[004]` therefore holds no node, its predicate fails against `None`, and `format_node_name(None)` renders `EOF`.

The report is accurate about the schema and silent about the cause. The `[✓]` on `[003]` is the schema's own type check succeeding on a node that happens to have swallowed the document, which is why the output reads as a formatting complaint about a block the output simultaneously certifies.

### Discrepancies

- [x] The message reported as "generic handling" is in fact the full MRP AST report (Resolved: it is descriptive about the schema but silent about the fence, and its `[✓] [003]` asserts that the rationale block parsed, so it reports the symptom rather than the cause).
- [x] An unclosed fence and a closed-but-truncated plan produce identical output (Resolved: mistletoe records no closing state, so only source-line arithmetic separates them; the predicate is derived and checked under Root Cause).
- [x] The rationale code block is reported as satisfied even when it swallowed the rest of the document (Resolved: the schema checks node type at fixed indexes, and absorbing extra lines does not change a node's type).
- [x] Whether the existing acceptance suites exercise every parser failure message, so a new one cannot ship without the AST block (Resolved: `tests/suites/acceptance/test_all_validation_errors_show_ast.py` and `tests/suites/acceptance/test_enhanced_validation.py` pass unchanged, because the new fence error reaches the AST block through the same `parse` wrapper as every other structural diagnostic).

### Investigation History

1. Grepped every reference to `Rationale` across `src`, `tests`, and `docs`; observed the read path in `_parse_strict_top_level` (`markdown_plan_parser.py:249-254`) and the structural vocabulary in `parser_reporting.py:188-196`, which concluded the failure must pass through the fixed-index schema.
2. Read `markdown_plan_parser.py`, `parser_reporting.py`, and `parser_infrastructure.py`; observed that `validate_plan_structure` compares four fixed indexes and raises on the first mismatch, and that `parse` re-formats only errors lacking the MRP block, which concluded that an unclosed fence must swallow `[004]` and that the doubled-prefix hypothesis was wrong.
3. Grepped for unclosed-fence coverage, truncation tests, and the mistletoe pin; observed no test asserting the current message and the `mistletoe>=1.3.0,<2` constraint, which concluded that a new diagnostic breaks no existing expectation.
4. Inspected `mistletoe.block_token.CodeFence` source; observed that `read()` stops at a matching delimiter or at end of input and retains no closure flag, which concluded that node-level detection is impossible.
5. Ran `spikes/debug/unclosed-rationale-fence/probe.py` over five plan shapes; observed identical output for the unclosed and closed-but-truncated cases, `[✓] [003] Code Block` in both, and a silently parsing unclosed fence placed after the rationale, which concluded that detection needs line arithmetic and that the post-rationale case is a separate defect shape.
6. Checked whether the harness can express the defect; observed that `FENCED_HEADING_RATIONALES["unclosed"]` is consumed only by the reviewer's splitter tests and never by `MarkdownPlanParser.parse`, and that `MarkdownPlanBuilder.build` always emits its own closing fence, which concluded that the guard must target the rationale's own fence and that a regression needs a hand-built plan or a builder escape hatch.
7. Verified that no `with_rationale(...)` call site passes content containing a fence line, which concluded that the blast radius is one production module plus its suites.
8. Censused the bug-number series; observed `Bug 66` as the highest id in `tests/suites/unit/test_mocking_harness.py` and listed the parser unit and acceptance suites, which concluded this artifact is number 67.
9. Derived the closure predicate and checked it against the probe's four distinct shapes; observed agreement in every case (table under Root Cause), which concluded the predicate is verified rather than inferred.
10. Implemented the guard and ran the parser, validation, and diagnostic suites together (`test_parser_errors.py`, `test_parser_resilience.py`, `test_parser_fence_cleanup.py`, `test_parser_formatting.py`, `test_enhanced_validation_integration.py`, `test_enhanced_validation.py`, `test_all_validation_errors_show_ast.py`); observed 30 passed with the three new regressions green and no pre-existing expectation broken, which concluded the fix holds without rewriting a single existing assertion.

## Solution

### Root Cause

Verified and fixed directly in the parser, within the small-change bound: one production module plus its matching test file, no new architectural boundary, and the suite green. `parser_reporting.py` needed no change, for the reason recorded under Affected Components.

A fenced code block's extent is decided by the delimiter that closes it, and mistletoe discards whether one was found. The node reaching the parser for an unclosed rationale fence is type-identical to a correctly closed one, so no schema predicate can separate them, and the distinguishing information exists only in the source text — which the parser already holds as `clean_content`.

The cheapest verified expression is the node's own line arithmetic, with `line_number` being the 1-based line of the opening delimiter in `clean_content`:

- `opening_line = rationale_node.line_number`
- `body_lines = len(rationale_node.content.splitlines())`
- `total_lines = len(clean_content.splitlines())`

The fence is closed when `opening_line + 1 + body_lines <= total_lines`, because the closing delimiter then occupies its own line. It is unclosed when that sum exceeds `total_lines`, because the fence ran to end of input instead. Checked against the probe:

| Probe case | Opening line | Body lines | Total lines | Closer line | Verdict |
| --- | --- | --- | --- | --- | --- |
| Unclosed four tildes | 7 | 8 | 15 | 16 (absent) | unclosed |
| Closed, no section heading | 7 | 2 | 10 | 10 | closed |
| Unclosed three backticks | 7 | 8 | 15 | 16 (absent) | unclosed |
| Valid control | 7 | 2 | 16 | 10 | closed |

Two gating conditions decide whether the predicate may fire at all. It applies only when child `[002]` is the level-two heading containing `Rationale` and child `[003]` is a `CodeFence`; a plan that omits the rationale heading must keep its existing `[002]` diagnostic rather than being misreported as an unclosed fence, and a `BlockCode` has no delimiter to close. It must run before `validate_plan_structure`, because that function raises the generic `[004]` mismatch first.

Three implementation constraints follow from where those numbers come from. `clean_content` is not visible inside `_parse_strict_top_level`, which receives only the stream and the document, so the normalized plan text is threaded in as a parameter, with the H1 title check still the first thing the method does. The arithmetic is computed on `clean_content` while the AST is built from `_preprocessor.process(clean_content)`, and `_FencePreProcessor.process` maps exactly one input line to one output line: its loop appends to `result` unconditionally and only ever trims trailing text on a six-or-more fence line. That one-to-one property is what makes the two line bases agree, so it must not be weakened by a preprocessor change that drops or inserts a line. Finally, `line_number` counts from 1 and `splitlines()` on the rstripped content produces no phantom trailing empty line, so the `<=` boundary is exact rather than an off-by-one accident.

Keeping the closed-but-truncated case on the current EOF message is the discriminator, not an oversight: that plan is genuinely missing a section heading, and its report is correct.

### Affected Components

- `src/teddy_executor/core/services/markdown_plan_parser.py`: `_raise_if_rationale_fence_is_unclosed` is new, and `_parse_strict_top_level` calls it once the H1 title is confirmed and before `validate_plan_structure(doc, start_idx)` runs, so the descriptive error preempts the `[004]` mismatch while every other structural diagnosis keeps its current text and wording. The helper's signature now takes the normalized plan text — `_parse_strict_top_level(stream, doc, clean_content)` — because the line arithmetic reads the source `parse` already holds.
- `src/teddy_executor/core/services/parser_reporting.py`: unchanged. Raising a one-line `InvalidPlanError` that carries the offending block lets `parse`'s existing wrapper render the uniform shape — headline, `### Expected Response Structure (MRP)`, `### Actual Response Structure` with the block marked `[✗]`, and the closing hint — so the failure surface stays identical to every other structural diagnostic without a second renderer.
- `docs/architecture/core/services/markdown_plan_parser.md`: records the `rationale_fence_closure` invariant beside `strict_top_level_schema` and names `_raise_if_rationale_fence_is_unclosed` in the internal-helpers paragraph, so the component contract stays truthful.
- `tests/harness/drivers/plan_builder.py`: unchanged. `build` always emits `## Rationale`, an opener, the content, and a matching closer, so it cannot express an unclosed rationale; the unit regressions build the plan text directly, which keeps the defect visible in the test instead of hiding it behind a builder option.
- `tests/suites/unit/core/services/test_parser_errors.py`: hosts the three regressions — `test_parser_names_an_unclosed_rationale_fence`, `test_parser_keeps_the_eof_diagnostic_for_a_closed_truncated_rationale`, and `test_parser_accepts_a_closed_rationale_carrying_an_unclosed_inner_fence`, the last pinning that an unbalanced fence inside the rationale stays content.
- `tests/suites/acceptance/test_enhanced_validation.py` and `tests/suites/acceptance/test_all_validation_errors_show_ast.py`: unchanged and green; they pin the user-visible failure output and the AST block, and the new message reaches them through the wrapper every structural error already uses.
- `tests/suites/unit/core/services/test_parser_reporting.py`: unchanged; it keeps pinning node-name rendering such as `Code Block (6 tildes)`, which the new message's AST block reuses.

### Follow-ups

Out of scope for this fix, recorded here so neither the Debugger nor a later reader assumes the guard covered them:

- An unclosed fence placed after the rationale parses successfully and silently swallows the rest of the document (probe case E: `parsed OK: actions=1`, with the stray text becoming a trailing code block). That is a different failure mode — silent content loss rather than a misleading diagnostic — and the line-arithmetic guard does not reach it.
- The reviewer's `rationale_sections` splitter already handles an unclosed inner fence by design and stays untouched.
- A document-wide fence-parity validator remains rejected for the reason recorded under Ruled Out.
