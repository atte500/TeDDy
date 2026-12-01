# Bug: No Empty Line Before "Plan AST with Highlighted Failures" Heading
- **Status:** Resolved
- **Milestone:** None
- **Vertical Slice:** None
- **Specs:** None

## Symptoms
A rendered report that contains the `### Plan AST with Highlighted Failures` heading places no empty line before that heading, so it abuts the preceding line instead of starting its own block.

Reproduction: build a validation-failure report carrying both `validation_result` and `validation_ast` — the shape `SessionReplanner.build_failure_report` and `SessionLifecycleManager.trigger_replan` always build — and render it through `MarkdownReportFormatter.format`. The output holds `...but found EOF.\n### Plan AST with Highlighted Failures`, a single newline where a blank line belongs.

## Context & Scope
### Regressing Delta
The heading is composed by `src/teddy_executor/core/services/templates/execution_report.md.j2`. The `## Validation Errors:` block ends with `{% endif -%}`, whose `-` strips every following whitespace character up to the next non-whitespace token, and the AST block that follows opens with `{% if report.validation_ast -%}` and emits `{{ report.validation_ast }}` directly (lines 103–104). The template already carries an explicit `{{ '\n' }}` separator for the seam *after* the validation blocks (line 110: `{% if report.validation_result or report.validation_ast %}{{ '\n' }}{% endif -%}`), but no separator exists for the seam *between* them.

### Environmental Triggers
None. The defect is deterministic and shape-driven: it appears whenever a report carries both `validation_result` and `validation_ast`, which is exactly the shape `SessionReplanner.build_failure_report` and `SessionLifecycleManager.trigger_replan` always build.

### Ruled Out
- `format_hybrid_ast_view` (`parser_reporting.py:143`) as the sole cause: it emits the heading without a leading newline, but the ast-only shape renders a correct blank line, so the separator is the template's responsibility, not the emitter's.
- String concatenation anywhere in Python: `validation_ast` is threaded verbatim (`session_orchestrator.py` → `session_replanner.py` / `session_lifecycle_manager.py` → `ExecutionReport.validation_ast`).
- The asymmetry with `format_structural_mismatch_msg`: that function composes a self-contained `InvalidPlanError` message by concatenation, a different composition regime that feeds `validation_result`, not `validation_ast`.
- The post-render sanitizer in `MarkdownReportFormatter.format`: it rstrips each line and collapses blank-line runs, so it can neither create nor remove the missing blank line.

## Diagnostic Analysis
### Causal Model
1. `SessionOrchestrator._handle_logical_validation_errors` renders `rich_ast = format_hybrid_ast_view(plan.source_doc, errors)`, whose first character is the `#` of `### Plan AST with Highlighted Failures`.
2. It passes `rich_ast` as `validation_ast` **and** the same errors as `validation_result` to `trigger_replan` (session) or `build_failure_report` (non-session). Both fields are always set together.
3. `MarkdownReportFormatter.format` renders `execution_report.md.j2` with `trim_blocks=True` and `lstrip_blocks=True`.
4. In the template, the `## Validation Errors:` block ends with `{% endif -%}`, which strips the whitespace run separating it from the AST block; the AST block then emits `{{ report.validation_ast }}`, beginning with the heading, so the report emits `...but found EOF.\n### Plan AST with Highlighted Failures` — one newline, no blank line.
5. A Markdown heading needs a blank line before it, so it does not open its own block and is rendered as part of the preceding paragraph.
6. When `validation_result` is empty the preceding `{% if %}` emits nothing and the header macro's own `\n\n` survives, which is why the ast-only shape renders correctly and why both existing guard tests stay green.

### Discrepancies
- [x] The `### Plan AST with Highlighted Failures` heading is not preceded by an empty line in the rendered validation-failure report (Resolved: the `## Validation Errors:` loop's `{% endif -%}` consumed the whitespace run before the AST block, whose emitted fragment begins with the heading itself; the block now emits its own guarded separator whenever `validation_result` also renders).
- [x] The single emitter returns the heading with no leading newline, which looked like the cause (Resolved: the ast-only shape already renders a correct blank line supplied by the template header, so the emitter is not the defect; the template owns the separator).
- [x] The pre-existing guard `test_validation_ast_is_separated_from_action_log_by_blank_line` passes while the bug exists (Resolved: it asserts only the seam *after* the AST block, and each guard test sets a single validation field, so the both-fields production shape is untested).
- [x] The obvious blanket predicate "no heading lacks a preceding blank line" over-reported two legitimate seams (Resolved: both hits are `## Resource Contents` followed by its `### \`path\`` children, H2 → H3 grouping that mirrors `## Action Log` over its action-type rows; the invariant that matches the reported defect is narrower — a heading never abuts body content — and it holds across every populated shape).
- [x] The watcher reported the pushed commit as blocked on an empty conclusion after the fix had landed (Resolved: run `46644509549` was still `in_progress` with its macos leg queued, so `gh run view --json conclusion` rendered the API's null as an empty string; the settled run concluded `success` with every `Test Suite` leg green, and `make ci-watch` now waits for `completed` before reading a conclusion).

### Investigation History
1. Located the single production emitter of the heading: `src/teddy_executor/core/services/parser_reporting.py:143` inside `format_hybrid_ast_view`; observed the heading carries **no** leading newline, and all four test assertions on it (`in output`, `startswith`) never inspect the preceding byte.
2. Traced `format_hybrid_ast_view` call sites; observed exactly one, at `session_orchestrator.py:719`, assigned to `rich_ast` and threaded onwards as `validation_ast`.
3. Traced `validation_ast`; observed no Python concatenation exists — the field is threaded verbatim into the Jinja2 template `execution_report.md.j2:103-110`, which is therefore the only composition site.
4. Built the MRE `spikes/debug/plan-ast-heading-spacing/01-plan-ast-heading-blank-line-mre.py` rendering the production formatter for both field shapes; observed `validation_ast only` → `[OK]` with preceding bytes ending `\n\n`, and `validation_result + validation_ast` → `[BUG]` with preceding bytes `'...but found EOF.\n'`. The bug shape is exactly the one production always builds.
5. Cross-checked the guard tests; observed `test_validation_errors_are_separated_from_action_log_by_blank_line` and `test_validation_ast_is_separated_from_action_log_by_blank_line` each set only one validation field, so the both-fields seam is untested.
6. Materialized the sandbox replica `spikes/debug/plan-ast-heading-spacing/replica_execution_report.md.j2` adding one guarded separator inside the AST block; observed `anchor count: 1` and a +56 byte delta, so the replica differs from production by exactly the proposed line.
7. Investigated whether that single line is sufficient and surgical by rendering all three reachable shapes through the production pipeline twice (`spikes/debug/plan-ast-heading-spacing/02-plan-ast-heading-replica-proof.py`, replica compiled with the formatter's own Jinja environment and passed through its own sanitizer); observed `validation_result + validation_ast` glued in production but blank-lined in the replica, with `validation_result only` and `validation_ast only` byte-identical and the `## Action Log` separator intact (`VERDICT: PASSED`), which proves the fix without touching `src/`.
8. Investigated whether this is an isolated slip by reading the template's history; observed commit `84371512 fix(report): keep a blank line before the action log on validation failures` closing the equivalent trailing seam earlier, which classifies this as the second occurrence of one defect class and motivated a shape-matrix guard instead of another single-field assertion.
9. Applied the proven line to `src/teddy_executor/core/services/templates/execution_report.md.j2` and replaced the two single-field guards with `test_validation_sections_start_their_own_block`, parameterized over `errors-only`, `ast-only`, and `errors-and-ast`; observed `19 passed` in the target file, the original MRE reporting `0 of 2` glued shapes, and the full suite green at `3139 passed, 5 skipped`.
10. Audited impact; observed `MarkdownReportFormatter` as the sole loader of `execution_report.md.j2` (`PackageLoader` plus `get_template`), so no other consumer reads those bytes, and observed the CLI execute path (`cli_helpers.py`) setting `validation_result` without `validation_ast`, which is why it never reached the seam.
11. Investigated whether the glue class extends past the validation seam by rendering three maximally populated shapes and scanning every heading outside a fence (`spikes/debug/plan-ast-heading-spacing/03-heading-separation-audit.py`); observed two hits, both `## Resource Contents` followed by a `### \`path\`` child, which is H2 → H3 grouping identical in shape to `## Action Log` over its action-type rows, so the coarse predicate over-reports and the defect-specific invariant is narrower: a heading must never abut *body content*.
12. Re-ran the audit with findings classified by predecessor kind; observed `0 heading(s) abut body content` and `2 heading(s) sit directly under another heading` across all three shapes (`VERDICT: every heading that follows body content starts its own block`), which proves the narrow invariant is satisfiable today and therefore enforceable as a suite guard, while the legitimate nesting stays untouched.
13. Added `test_headings_never_abut_body_content` to the blocking test suite, parameterized over `validation-sections`, `resource-contents`, and `user-reply-and-request`, rendering populated shapes and rejecting any heading whose predecessor is body content; observed `22 passed`. The first run emitted `SyntaxWarning: invalid escape sequence '\`'` from the helper's docstring, which was corrected because a docstring is a plain string literal, not Markdown.
14. Ran `ruff check` on that file and observed `PLR0913 Too many arguments in function definition (6 > 5)` on the shared `_get_report` builder, which had grown one parameter per report field as new sections gained coverage; replaced its four optional per-field parameters with `**overrides` forwarded to `ExecutionReport`, so the builder no longer mirrors the domain model's field list and no suppression is needed — the fix removes the growth curve rather than the warning it produced. Observed `ruff check` clean and the target file still green.
15. Verified the fix on remote CI by watching the pushed commit `20ab0c62`; observed the watcher block once on an empty conclusion while run `46644509549` was still `in_progress` (the macos leg queued), then observed the settled run conclude `success` with all three `Test Suite` legs green and `Quality Checks` failing the identical seven steps the base run `46644452660` fails, so every red step is pre-existing debt owned by [Milestone 5](/docs/project/milestones/05-quality-gate-debt-reconciliation.md) and none was introduced here.

## Solution
### Root Cause
In `execution_report.md.j2` the validation-errors loop closes with `{% endif -%}`, whose `-` consumes every following whitespace character up to the next non-whitespace token. The AST block follows immediately, opens with `{% if report.validation_ast -%}`, and emits `{{ report.validation_ast }}`, a fragment whose first character is the `#` of `### Plan AST with Highlighted Failures` (`format_hybrid_ast_view` returns that heading with no leading newline). With both fields set — the shape production always builds — the stripped gap leaves exactly one newline, so the heading abuts the last error line and never opens its own Markdown block. The ast-only shape stayed correct because the AST block then follows the header macro directly, whose own `\n\n` survives, which is also why both pre-existing guards stayed green.

The fix was proven in the sandbox replica first and then applied directly to production: one guarded separator line inside the AST block, `{% if report.validation_result %}{{ '\n' }}{% endif -%}`, which is a no-op for the ast-only shape, plus a shape-parameterized regression test replacing the two single-field guards. Scope stayed within one production file and its matching test file, and the full suite is green.

Because this defect class has now occurred twice, the guard states the invariant over the class rather than over one seam: `test_headings_never_abut_body_content` renders three populated report shapes and rejects any heading whose predecessor is body content, so a section added later fails a build instead of shipping glued, and the legitimate H2 → H3 nesting that the coarse predicate flagged stays untouched. The rule is recorded in `ARCHITECTURE.md` under Report Section Separation. The guard lives in the blocking test suite rather than a `manual`-stage structural hook because it reads rendered bytes: a template remodelled by macros still trips it, whereas a source scanner over `-%}` placements would not.

Verified on remote CI: the pushed commit `20ab0c62` concluded `success` on run `46644509549`, with all three `Test Suite` legs green and `Quality Checks` failing the same seven pre-existing steps its base run `46644452660` fails.

Verified again after the tooling follow-up: commit `a46a46e0` concluded `success` on run `46646863789`, having rebased onto three upstream commits with one conflict resolved inside [Milestone 5](/docs/project/milestones/05-quality-gate-debt-reconciliation.md)'s over-cap inventory, and the suite was green at `3153 passed, 5 skipped` after that replay.

Preserved evidence in `spikes/debug/plan-ast-heading-spacing/`:
- `01-plan-ast-heading-blank-line-mre.py` renders the production formatter for each validation shape and prints how many still glue the heading. It passes before and after the fix because it reports the observation instead of asserting a state.
- `02-plan-ast-heading-replica-proof.py` compares the shipped template against the replica across all three shapes. It encodes the *pre-fix* delta, so it exits 1 on an already-fixed template (`production no longer reproduces the glued heading`) by design. Its durable successor is the parameterized regression test in the suite.
- `replica_execution_report.md.j2` is the sandbox copy carrying the one guarded separator.

Both rendering sites route through that same template — `cli_helpers.py:288` for the execute path and `session_lifecycle_manager.py:785` for the session turn — so every surface that renders the report inherits the defect and the fix alike.

### Affected Components
- `execution_report.md.j2`: the guarded separator added inside the AST block, and the adjacent comment reworded to state that both validation seams emit their separator explicitly.
- `MarkdownReportFormatter` / `IMarkdownReportFormatter`: sole consumer of the template; no code change required.
- `SessionReplanner.build_failure_report` and `SessionLifecycleManager.trigger_replan`: produce the both-fields shape that triggered the defect; no change required.
- `format_hybrid_ast_view` (`parser_reporting.py`): deliberately unchanged — it emits a standalone section fragment, and the composition site owns the separators between sections.
- `test_formatter_action_logs.py`: `test_validation_errors_are_separated_from_action_log_by_blank_line` and `test_validation_ast_is_separated_from_action_log_by_blank_line` replaced by `test_validation_sections_start_their_own_block`, parameterized over `errors-only`, `ast-only`, and `errors-and-ast`.
- CLI execute path (`cli_helpers.py`): sets `validation_result` without `validation_ast`, so it never reached the seam; unchanged and now covered by the `errors-only` case.
- `test_formatter_action_logs.py` (continued): `test_headings_never_abut_body_content` added as the class-level guard over three populated shapes, with `_populated_action_logs`, `_report_with_*`, and `_headings_abutting_body` supplying them; `_get_report` now forwards `**overrides` to `ExecutionReport` so the builder does not gain a parameter per report field. The module crossed the 500-line advisory cap at 543 lines (408 before this fix), recorded in [Milestone 5](/docs/project/milestones/05-quality-gate-debt-reconciliation.md) rather than fixed here.
- `ARCHITECTURE.md`: the Report Section Separation rule added under Key Architectural Decisions, naming the mechanism, the invariant, and the guard that enforces it.
- `## Resource Contents` and `## User Reply` seams: audited and deliberately unchanged, since their headings follow either a parent heading or a blank line.
