# Bug: A Rationale Fence That Closes Early Is Reported as a Downstream Structural Mismatch
- **Status:** Resolved
- **Milestone:** Ad-hoc (00)
- **Vertical Slice:** —
- **Specs:** —

## Symptoms

Expected: a plan whose `## Rationale` fence is closed, but closed before the plan's `## Action Plan` or `## Message` heading, reports that fence — the line it opened on, the line it closed on, and what took the section heading's place.

Actual: the report describes whichever node landed in the schema's `[004]` position and marks the rationale block as satisfied, so the cause is never named. Two arrangements of the plan text reach this.

Shape A — the fence closes on the delimiter meant to open the block below it, so the rationale keeps `## Action Plan` and its first action heading as body text and `[004]` holds that action's command:

~~~~~text
Plan structure is invalid. Expected a Level 2 Heading containing 'Action Plan' or 'Message', but found Paragraph: "echo hello".
~~~~~

Shape B — the fence closes after the rationale's first subsection, so the blocked rationale strands its remaining subsections at top level and `[004]` holds one of them:

~~~~~text
Plan structure is invalid. Expected a Level 2 Heading containing 'Action Plan' or 'Message', but found Heading (Level 3): "Expectation".
~~~~~

Both reports mark the rationale code block `[✓]` in the actual-structure block, which is what makes them actively misleading: they certify the one node the author has to change, and the closing hint then advises checking code-block formatting that the AST has just accepted.

Reproduction — Shape A. The rationale opens on line 7, its body spans eight lines, and it closes on line 16, the delimiter meant to open the `EXECUTE` block:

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

### `EXECUTE`
- **Description:** x
- **Expected Outcome:** y
~~~~
echo hello
~~~~

### `READ`
- **Resource:** `README.md`
- **Description:** z
~~~~~

Reproduction — Shape B. The rationale opens on line 7 and closes on line 10, stranding `### Expectation` and the rest of the rationale above the schema:

~~~~~markdown
# Probe Plan
- **Agent:** Pathfinder
- **Plan Type:** Documentation
- **Status:** ON-TRACK

## Rationale
~~~~
### Summary
Some reasoning.
~~~~

### Expectation
It should name the fence.

~~~~
## Action Plan
~~~~

### `READ`
- **Resource:** `README.md`
- **Description:** z
~~~~~

Reported after the fix, Shape A:

~~~~~text
Plan content is invalid: The `## Rationale` code fence opened on line 7 with `~~~~` runs through `## Action Plan` on line 11 and closes at line 16, which belongs to the block below it, so the plan has no section heading after the rationale; add a matching `~~~~` line before `## Action Plan`.
~~~~~

Reported after the fix, Shape B:

~~~~~text
Plan content is invalid: The `## Rationale` code fence opened on line 7 with `~~~~` closes at line 10, and the plan continues with `### Expectation` where the `## Action Plan` or `## Message` heading belongs; close the fence after the whole rationale and add the missing section heading.
~~~~~

Both regressions live in `tests/suites/unit/core/services/test_parser_errors.py` as `test_parser_names_a_rationale_fence_closed_on_the_next_block_delimiter` and `test_parser_names_a_rationale_fence_closed_before_the_rationale_ends`, beside `test_parser_accepts_a_rationale_fence_closed_before_the_section_heading`, which pins that the same text with the fence closed in the right place parses into one action.

## Context & Scope

### Regressing Delta

None, and none is needed to explain the behaviour. The report follows from the arithmetic of a fixed-index schema combined with mistletoe's delimiter matching, not from a specific change: the schema asks whether position `[004]` holds a level-two section heading, and a rationale that terminated early puts something else there.

### Environmental Triggers

None. The behaviour is platform-, provider-, and delimiter-independent: any fence character at any length produces the same report, because the parser derives everything from the plan text alone.

### Ruled Out

- **The guard shipped under Bug 67 already covering these shapes.** `_raise_if_rationale_fence_is_unclosed` compares `line_number + 1 + len(content.splitlines())` against the document's line count, which asks only whether the fence ran to end of input. Both shapes here find a closer, so the sum lands inside the document and the guard returns without raising.
- **A paragraph directly after a correctly closed rationale.** A stray sentence following the rationale is not evidence of a fence problem, so it keeps the generic `[004]` mismatch. Re-attributing it would trade a misleading report for an incorrect one, naming a fence that is correct.
- **Node-level detection.** A `CodeFence` node retains `indentation`, `delimiter`, `info_string`, `language`, and the body; no attribute records where or whether a closer was found, so only source-line arithmetic separates these shapes from a valid plan.
- **A document-wide fence-parity check.** Rejected for the reason recorded under Bug 67: the reviewer's rationale splitter deliberately tolerates an unclosed inner fence, and any rationale that shows a fenced example is unbalanced in raw text while being entirely valid.
- **A false positive on a rationale quoting an example plan.** Closed by the gate rather than by inspection: the arms run only when no top-level node carries an `## Action Plan` or `## Message` heading, and a plan whose rationale quotes one inside an inner fence still carries its real heading, so it returns before scanning. Verified by parsing such a plan (`parsed OK: actions = 1`).

## Diagnostic Analysis

### Causal Model

Verified. A fenced code block's extent is decided by the delimiter that closes it, and mistletoe records no closing state. When the rationale's own closing delimiter is missing from where it belongs, the block terminates on the next delimiter it meets — the one opening the block below it in Shape A, or the first stray one after a truncated rationale in Shape B. In both cases `[003]` remains a `CodeFence`, so the schema's type predicate succeeds and marks it satisfied, while the section heading is either inside that block or stranded above the schema's reach. `validate_plan_structure` walks its fixed four-entry schema by index, finds at `[004]` a node whose predicate fails, and reports that node as the offender.

The report is accurate about the schema and silent about the cause, and the `[✓]` on `[003]` is why a reader has no thread to pull.

### Discrepancies

- [x] The report blamed a downstream paragraph or a level-three heading for not being a level-two section heading (Resolved: the check now measures the fence against the section heading and names both).
- [x] The rationale code block was marked satisfied even after absorbing or stranding the section heading (Resolved: the block is now the offending node, so the actual-structure view marks it `[✗]`).
- [x] Whether this is the defect recorded under Bug 67 (Resolved: 67 covers a fence that never closes, while these shapes close, so the source arithmetic sees them as closed and only the section heading's absence separates them).
- [x] Whether the fix can reject a valid plan whose rationale quotes an example plan (Resolved: the arms run only when no top-level node carries a section heading, and the inner-fence control parses).

### Investigation History

1. Located the structure-error text in `parser_reporting.py` and the rationale naming path in `markdown_plan_parser.py`; observed that Bug 67 had already shipped `_raise_if_rationale_fence_is_unclosed`, which concluded the open question was coverage rather than absence.
2. Read Bug 67 and `plan-format-validation.md`; observed that its guard's only predicate is "did the block reach end of input" and that the spec requires specific, self-correcting feedback, which concluded a second shape could be uncovered.
3. Parsed a hand-built foreign-closer payload against the then-current build; observed the exact misleading report with `[✓] [003]` and a paragraph at `[004]`, while the correctly closed control parsed into two actions, which concluded the coverage gap was real rather than theoretical.
4. Read `validate_plan_structure` and `format_structural_mismatch_msg` in full; observed that both compose the whole report internally, which concluded a parser-raised `InvalidPlanError` inherits the uniform shape and no second renderer is needed.
5. Added the foreign-closer arm and ran the parser suite plus the full suite; observed 18 parser tests and 3140 total passing, which concluded the arm held.
6. Captured the post-fix message verbatim and parsed a valid plan quoting a section heading inside an inner fence; observed the fence named on lines 7, 11, and 16 with `[✗] [003]`, and `parsed OK: actions = 1`, which concluded the gate closes the false-positive risk.
7. Parsed a real session plan that had failed validation in the same way; observed its rationale closing at line 18 right after `### Summary`, the intended closer then opening a fence that swallowed `## Action Plan` and `### EXECUTE`, and `[004]` holding `### Expectation`, which concluded a third arrangement exists that the foreign-closer arm cannot name.
8. Added the second arm behind the same gate and re-ran the suites; observed 19 parser tests and 3141 total passing, which concluded both closed-early shapes are named without disturbing Bug 67's EOF diagnostic or the valid inner-fence plan.

## Solution

### Root Cause

Verified and fixed directly in the parser, within the small-change bound: one production module plus its matching test file, no new architectural boundary, suite green.

`_raise_if_rationale_fence_is_unclosed` keeps owning the source measurement, because a fence's closing state exists only in the text. Two changes follow from that:

- A fence that does close mid-document is no longer treated as settled. It is handed to `_raise_if_rationale_fence_ended_early`, which first returns unless the document is missing its section heading entirely — the condition that makes the plan unsalvageable, and the only gate under which the check cannot reject a valid plan — then names the first arrangement it can prove: a rationale body carrying a `## Action Plan` or `## Message` line, reported with that line's source position and the line the fence closed on; or, when the body carries none, a `[004]` node that is a heading deeper than level two, reported with that heading and the closing line.
- The child count must exceed four before either arm runs, so a closed-but-truncated plan keeps the missing-heading diagnostic Bug 67 chose deliberately.

The residual ambiguity is bounded and stated in the helper's docstring: a plan that omitted its own section heading while its rationale quoted one as bare prose is diagnosed as a swallowed heading. The message reports what the block contains and which line closed it, both of which hold in either reading, so the operator still gets a true statement plus the action that fixes the fence.

The unclosed fence placed after the rationale remains a separate, silent content-loss shape and is unchanged here; it is recorded as a follow-up under Bug 67.

### Affected Components

- `src/teddy_executor/core/services/markdown_plan_parser.py`: `_raise_if_rationale_fence_is_unclosed` now delegates its closed branch to the new `_raise_if_rationale_fence_ended_early`, which owns both closed-early arms behind the missing-section-heading gate.
- `tests/suites/unit/core/services/test_parser_errors.py`: hosts the two new regressions and keeps Bug 67's three, which must stay green.
- `docs/architecture/core/services/markdown_plan_parser.md`: the `rationale_fence_closure` invariant states the closed-early coverage, its gate, and the child-count guard, and the internal-helpers paragraph names the new helper.
- `docs/project/debugging/70-rationale-fence-closed-early.md`: this record.
- `docs/project/specs/plan-format-validation.md`: unchanged; its structural checks state what a plan must contain, and this fix changes only how a violated structure is reported.
