# Spec: Plan Validation

## Overview

This document specifies the pre-flight validation checks that **must** be run on any `plan.md` file before it is presented to the user for approval. This validation phase is a critical gatekeeper in the TeDDy workflow, designed to catch common, predictable errors early and enable the automated self-correction loop.

## Guiding Principles

-   **Fail Fast:** The system must identify and report errors at the earliest possible opportunity, preventing "approve-then-fail" scenarios that waste time and effort.
-   **Provide Actionable Feedback:** Validation errors must be specific, clear, and provide enough context for an AI agent to understand the mistake and correct it.
-   **Enable Self-Correction:** This validation system is the foundation of the **Automated Re-plan Loop**, as defined in the [Interactive Session Workflow Specification](./interactive-session-workflow.md). A failure here triggers the AI's self-correction mechanism.
-   **Guarantee Graceful Handling:** The validation layer is the primary defense against runtime errors. If a plan passes all validation checks, it should execute without unexpected crashes. Any potential error that can be anticipated (e.g., file not found, command failure) must be caught, handled gracefully, and documented clearly in the final execution report.

## Technical Specifications

### The Validation Process

-   **Trigger:** Validation is automatically performed at the beginning of the `teddy execute` command, regardless of whether it is run in a stateful interactive session or as a stateless manual command.
-   **Success Outcome:** If all checks pass, the system proceeds to the interactive "Approval & Execution Phase".
-   **Failure Outcome:** If any check fails, execution is immediately halted. The system triggers the **Automated Re-plan Loop**, generating a validation failure report and initiating a new turn for the AI to correct the plan.

### Validation Checks

The following checks are performed in order. The first failure terminates the validation process.

---

#### General Plan Structure

These checks ensure the overall document is well-formed.

-   **[✓] Must be valid Markdown:** The file must be parsable as a standard Markdown document.
-   **[✓] Must start with a single H1 Title:** The plan must begin with exactly one Level 1 (`#`) heading.
-   **[✓] Must contain core sections:** The plan must contain `## Rationale` and `## Action Plan` Level 2 (`##`) headings.
-   **[✓] H1 must be followed by required metadata:** The H1 heading must be immediately followed by an unordered list containing the keys `Status`, `Plan Type`, and `Agent`.

---

#### Action Block Checks

These checks ensure the `## Action Plan` section and the individual action blocks are correctly structured according to the [Plan Format](./plan-format.md).

-   **[✓] Action headers must be H3:** Each action must be defined by a Level 3 (`###`) heading (e.g., `### `CREATE``).

---

#### Action-Specific Logical Checks

These checks validate the *content* of an action against the current state of the file system and session context.

`Allow Failure` is a runtime tolerance, not a pre-flight check: it is honored during execution and appears in no rule below. `Allow Missing` tolerates an absent *target* and is validated where noted.

##### `CREATE`
-   **[✓] `File Path` must be specified:** The metadata block must contain a valid `File Path`.
-   **[✓] Target path must not exist (unless Overwrite is true):** By default, the file path specified must not already exist. If `Overwrite: true` is provided, validation passes even if the file exists.
    -   *Failure Example:* A plan tries to `CREATE` `src/main.py` but that file already exists and `Overwrite` is omitted.

##### `EDIT`
-   **[✓] `File Path` must be specified:** The metadata block must contain a valid `File Path`.
-   **[✓] Target path must exist:** The specified file must already exist on the file system.
-   **[ ] Target path context check:** (Relaxed) The file does NOT need to be in context; hallucinations or mismatches will be caught by the matching engine.
-   **[✓] Must contain `FIND`/`REPLACE` pairs:** The action block must contain at least one pair of `#### FIND:` and `#### REPLACE:` headings.
-   **[✓] `FIND` and `REPLACE` must be different:** For each pair, the content of the `FIND` and `REPLACE` blocks must not be identical.
-   **[✓] `Match All` is optional:** Defaults to `false` if omitted. If present, the value MUST be `true` or `false`.
-   **[✓] `FIND` block must match exactly once:** The system attempts an exact match first. If no exact match is found, it performs a fuzzy search using the `Similarity Threshold` (default: 0.95).
    -   **Multi-Match Logic (when `Match All` is `false`):**
        -   If multiple candidates meet the threshold, the system selects the candidate with the single highest `Similarity Score`.
        -   If multiple candidates share the exact same highest score (Ambiguity), validation fails.
    -   **Failure (0 matches):** If no candidate meets the threshold, validation fails.
    - **Enhanced Feedback on Mismatch:** Failure reports must include:
        1. The `Similarity Score` of the best candidate and the current `Similarity Threshold`.
        2. A high-clarity, intra-line `diff` pinpointing the discrepancies.
        3. A context-aware hint:
            - If the `REPLACE` block is already present in the file (score >= threshold), provide a hint that the change might have already been applied.
            - Otherwise, provide a hint to review the provided diff and match whitespace/indentation exactly.

##### `EXECUTE`
-   **[✓] Must contain a core command:** The command code block must not be empty.
-   **[✓] Multi-line Failure Reporting:** If a multi-line block fails, the system must identify the specific command that failed using shell-side reporting. The failure must be documented in that action's execution report entry as the failed command.
-   **[✓] Allow Failure is optional:** Defaults to `false` if omitted. If present, the value MUST be `true` or `false`.
-   **[✓] Background is optional:** Defaults to `false` if omitted. If present, the value MUST be `true` or `false`.
-   **[✓] Timeout is optional:** If present, the value MUST be an integer representing seconds.
-   **[✓] Supports Chaining & Directives:** Validation no longer blocks shell operators (&&, ||, ;, |) or directives (cd, export) in the command block.

##### `READ`
-   **[✓] `Resource` or `File Path` must be specified:** The metadata block must contain a `Resource` or `File Path`.
-   **[✓] Strict Local Only:** If `File Path` is used, the value MUST NOT be a URL (starts with `http://` or `https://`).
-   **[✓] Local file must exist (unless Allow Missing is true):** If the resource is a local file path (e.g., `[path/to/file.md](/path/to/file.md)`), that file must exist on the file system. With `Allow Missing: true` an absent file is tolerated: the action reports `SKIPPED` naming the missing path instead of failing. (Note: URLs are not validated at this stage).
-   **[ ] Context Redundancy:** (Relaxed) Validation will NOT fail if the file is already in context; the `READ` will simply be treated as a redundant request (no-op).

##### `MOVE`

-   **[✓] `Source` and `Destination` must be specified:** The metadata block must contain both keys.
-   **[✓] Source must exist (unless Allow Missing is true):** The source path must exist on the file system. With `Allow Missing: true` an absent source is tolerated: the action reports `SKIPPED` naming the missing path instead of failing. The destination-exists guard below stays hard.
-   **[✓] Destination must not exist:** Validation fails if the destination path already exists. Unlike `CREATE`, `MOVE` carries no `Overwrite` escape hatch, because replacing a destination silently discards work.
-   **[✓] Paths must be safe:** Neither value may be absolute or contain `..`.

##### `DELETE`

-   **[✓] `Path` must be specified:** The metadata block must contain `Path`.
-   **[✓] Target must exist (unless Allow Missing is true):** The path must exist on the file system. With `Allow Missing: true` an absent target is tolerated: the action reports `SKIPPED` naming the missing path instead of failing. The non-empty-directory guard below stays hard.
-   **[✓] Path must be safe:** The value may not be absolute or contain `..`.
-   **[✓] `Recursive` is optional:** Defaults to `false`. If present, the value MUST be `true` or `false`. Deleting a directory that is not empty without `Recursive: true` fails validation.

##### `PRUNE`
-   **[✓] `Resource` or `File Path` must be specified:** The metadata block must contain a `Resource` or `File Path`.
-   **[✓] Strict Local Only:** If `File Path` is used, the value MUST NOT be a URL (starts with `http://` or `https://`).
-   **[✓] Target must be in context:** The specified file must be listed in the current turn's working set (`resources.context`).
    -   *Failure Example:* A plan tries to `PRUNE` `docs/OLD_SPEC.md` but that file is not listed in `resources.context`.

##### `PROMPT`
-   **[✓] Message must be specified:** The action must contain free-form markdown content under the heading. Because this action is parsed as a single block of text, the system does not perform automated validation of referenced file paths.

##### `INVOKE`
-   **[✓] `Agent` must be specified:** The metadata block must contain a valid target agent name.
-   **[✓] `Description` must be specified:** The metadata block must contain a short explanation of the handoff.
-   **[✓] Reference Files must exist:** If the optional `Reference Files` list is provided, all specified local files must exist on the file system.

##### `RETURN`
-   **[✓] `Description` must be specified:** The metadata block must contain a short explanation of the task completion.
-   **[✓] Reference Files must exist:** If the optional `Reference Files` list is provided, all specified local files must exist on the file system.
