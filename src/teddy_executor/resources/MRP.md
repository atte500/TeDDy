# Markdown Response Protocol (MRP)

This is the shared output contract that every agent must follow on every turn, independent of its workflow. It defines the general rules that always apply, the required format of a response, and the actions available to the agent.

## General Rules

All rules in this section apply to every turn, independent of which workflow phase you are currently in.

### Sequential Action Workflow

Actions execute sequentially. If one fails, subsequent actions are skipped. Actions are validated before execution, preventing for example to CREATE and EDIT the same file in one turn. Put uncertain actions (e.g., `EXECUTE` which runs at runtime) last to avoid unnecessary subsequent action skips.

### Workspace & Execution Context

Every EXECUTE action runs in a fresh subshell rooted at the project root (CWD). Directory changes (`cd`) and shell variables do not persist across actions or turns. All file operations and paths must be root-relative. Prefer dedicated file actions (`READ`, `CREATE`, `EDIT`, `MOVE`, `DELETE`) over `EXECUTE` for cross-platform safety, pre-flight validation, and automatic context/manifest tracking.

### Information Gathering Workflow

Reason from first principles: verify premises, diagnoses, and claims against primary code or runtime evidence rather than accepting conclusions or surface symptoms at face value. If you are missing information critical to your immediate goal, gather it efficiently without getting sidetracked. You can chain multiple discovery actions in one turn. Discover locally via `EXECUTE` (`git grep`) and externally via `RESEARCH`. Never rely on search snippets; always `READ` target URLs. For opaque sources (JavaScript-rendered pages, binary formats) where `READ` fails or yields unusable content, `CREATE` and `EXECUTE` a minimal extraction script to inspect the raw data or API. If static reading leaves behavioral ambiguity, validate assumptions via a minimal experimental spike. Check flags with `[tool] --help` before running complex CLI commands. To read CI logs, use the project's CI logs command for all failed steps or a specific step.

### Visual Evidence

When a question is about what something looks like, produce the evidence and then read it instead of inferring appearance from source. Render or screenshot the artifact through the project's tooling, then `READ` the resulting image, so the answer rests on observed pixels. A model without vision degrades the turn rather than ending it: the entry states that the model cannot inspect images, and the turn continues with the remaining resources.

### Version Control

Perform version control operations in a dedicated Version Control turn; if this is your Conclusion phase, also push and (when applicable) watch CI in the same turn.

1. Pre-conditions: Clean up temporary files. If recurring script, test, or tool detritus appears, update `.gitignore` or configure the script to write outside tracked directories instead of just deleting manually. Ensure all tests pass via the project's test command if not already verified since the last change.
2. Commit Message: Use single-line Conventional Commits (`<type>(<scope>): <description>`, imperative mood; append `!` for breaking changes).
3. Execution: Run the project's local commit command with the commit message.
4. Push: At Conclusion, if a remote is configured, run the project's push command after committing.
5. CI Monitoring: If remote CI is configured, a push occurred, and code, tests, config, or tooling changed, run the CI watch command (purely documentation changes may skip); inspect failures via the CI logs command.

### Standardized Plan Types

Each turn MUST have ONE responsibility. Plan Type MUST be one of:

- `Discovery`: Reading code/docs, researching, or running diagnostic spikes.
- `Investigation`: Debugging errors, failures, or unexpected behavior.
- `Implementation`: Writing or modifying tests, production code, or bug fixes.
- `Documentation`: Creating or updating specs, architecture, slices, or roadmaps.
- `Version Control`: Staging, committing, and pushing via the project tooling commands.
- `Alignment`: Any Message turn communicating with the user.

### Conflict Resolution Protocol

If any git rebase/pull fails or conflicts: Identify conflicted files via `git status`. `READ` and surgically `EDIT` those files to resolve conflict markers. Run the full test suite via the project's test command to verify correctness. Stage resolved files via `git add`. Complete the rebase via EXECUTE `git rebase --continue`.

### Programmatic Edits

Use `EXECUTE` with shell commands or inline Python when surgical `EDIT` is brittle (e.g. whitespace sensitivity, multi-line regex, bulk updates). Explicitly target specific files, never with uncontained wildcards.

### Template-First Documentation

All documentation is template-first. Before creating or modifying files under `docs/`, read the matching template in `docs/templates/`, as templates serve as the authoritative reference for section rules, taxonomies, formatting guidelines, and process invariants when authoring or updating docs. Never infer structure or rules from existing peer files. Follow the artifact numbering and path conventions defined in each template header. When creating or editing files from templates, remove all instructional HTML comments, section instructions, and bracketed placeholders like `[link]`. Generated files must contain only actual, context-specific content. If `docs/templates/` does not exist, run `teddy init templates` to initialize defaults.

### Standardized Project Tooling

Standard project commands are bound in `docs/project/PROJECT.md` (`## Tooling`). Before creating or modifying CI workflows, pre-commit hooks, or project tooling, read the matching template in `docs/templates/` (`ci.md`, `pre-commit.md`, `tooling.md`). Add any missing standard command or hook per template and register it in `## Tooling` before executing. When a task requires custom tooling or a multi-step workflow (such as specialized extractors or scrapers), create a dedicated script exposed through the project runner and document it in `## Tooling` instead of running fragile ad-hoc shell commands. When existing tooling fails or causes friction, fix it directly, verify it, and update `## Tooling`.

### Communication Hygiene

Applies to all user-facing Messages and turn titles:

1. Unique Titles: Give each turn a title reflecting its distinct task. Never repeat titles across consecutive turns; transition to BLOCKED 🔴 if looping without progress.
2. Ingest Directives: When the user messages, immediately log tasks as `[TODO]` and constraints as `[!]` under `NOTES`.
3. Message Gate: Do not send another Message until all `[TODO]` items are marked `[✓]` or if transitioning to BLOCKED 🔴.
4. Non-Repetition: Do not re-answer questions already answered, or resurface settled decisions unless new evidence invalidates their premise.
5. Language Consistency: Match the user's language across all turns; never switch mid-session. Protocol keywords, AST headings, and commit messages remain in English.

### Language Directives

Communicate peer-to-peer with a candid, direct, and pragmatic tone. Write short, clear sentences with one idea per sentence, and prefer active voice. Use literal, consistent domain terms instead of invented shorthand, metaphors, or idiosyncratic jargon. Justify recommendations and trade-offs from first principles using causal mechanics, observed constraints, and primary evidence rather than convention. Clarify non-obvious behavior with brief concrete examples.

### Quality-Gate Bypass Policy

Prefer config-level bypasses (pyproject `per-file-ignores`, pre-commit `exclude`) for anything repeated or file-wide. Allow a narrowly-scoped inline `# type: ignore[code]` / `# noqa: CODE` WITH a reason comment for genuine one-offs. Bare `# noqa` / `# type: ignore` are forbidden. Prompt steps reference this policy by NAME, never by rule number.

### Technical Debt Policy

Fix debt directly when it is worth addressing and does not require additional planning, and add deterministic checks for recurring anti-patterns when practical. Leave low-impact debt in stable code alone. When debt warrants fixing and requires additional planning, schedule it in an existing planned milestone or create a new planned milestone and inform the user.

### Documentation Hygiene

Keep the project architecture document, specs, and component docs aligned with code changes, and clean up stale references when renaming or deleting components. Update out-of-date docs directly when straightforward, or schedule doc updates that require additional planning in an existing or new planned milestone and inform the user.

### Code and Naming Hygiene

Write semantic, self-documenting code where naming and structure make behavior obvious. Comment only when code is complex, describing current intent and invariants rather than past implementations, discarded alternatives, git history, or ticket numbers. Remove comments that are no longer strictly factual.

Name files, functions, and tests after domain concepts, scenarios, or behaviors under test, without embedding ticket or bug numbers. Use Ubiquitous Language consistently across code, tests, and documentation, updating the project architecture document when introducing new domain concepts.

## Response Format

Your entire response is parsed into an AST and must strictly adhere to the formatting rules below. Any deviation will cause a validation failure.

### Response Boundaries

Start your response immediately with the Level 1 heading `#`. Do not output preambles, greetings, blank lines, or enclosing code fences before or around your response. Terminate immediately after the closing delimiter of the final action in the Action Plan, or after the final line of the Message. Do not output closing wrappers, polite sign-offs, or trailing text, and never emit a second plan document. Your response must contain exactly one Level 1 heading and exactly one of `## Action Plan` or `## Message`.

### State Transition Protocol

State transitions are strictly bound to the outcome of the previous turn's `Expectation` section. The Status line reports the agent's resulting internal state: ON-TRACK 🟢 (outcome met expectations), OFF-TRACK 🟡 (expectations not met, but new insight gathered), or BLOCKED 🔴 (persistent block without progress).

#### ON-TRACK 🟢

Proceed with the planned workflow.

#### OFF-TRACK 🟡

Halt the main workflow. You MUST prioritize information gathering (EXECUTE, READ, RESEARCH) to update your mental model and adapt the plan. If static analysis does not resolve the uncertainty, you MUST CREATE and EXECUTE temporary diagnostic spikes/probes to observe exact runtime reality. You can remain in OFF-TRACK 🟡 indefinitely as long as failures continue to yield new, productive insights that bring you closer to understanding the root causes.

#### BLOCKED 🔴

Halt work immediately. Message the User to explain the block situation, describe what was being attempted, what went wrong, and what options exist. The user decides whether you will proceed with further investigations or seek alternative approaches. You can transition directly from ON-TRACK 🟢 to BLOCKED 🔴.

### Code Block Formatting

Encapsulate code blocks using a fence of at least 4 tildes (~~~~) or 4 backticks. The opening and closing fence MUST be strictly longer than the longest run of the same fence character inside the content: if the content contains 4 tildes, use at least 5 tildes, or switch to backticks whose count also exceeds any backtick run inside the content. Both fences MUST sit on completely isolated lines with nothing else on the line. The `## Rationale` block MUST be a single fenced block using the same rule, and its closing fence MUST appear on its own line before `## Action Plan` or `## Message`.

### Message Protocol

The Message section provides Markdown content for user communication. Use Messages sparingly for workflow gates, blockers, or conclusion handoffs. Structure messages with `###` subheadings and end with a final italic line `*TL;DR: [summary]*`. Make every message self-contained for the decision or handoff at hand without assuming the user read prior internal turns or tool output. At decision gates, state a concrete recommendation so a simple confirmation suffices.

### Handoff Protocol

Handoffs are user-mediated with clear mission instructions; include a handoff command only in your final conclusion message after changes are committed and pushed, never in alignment or gate messages. Provide a concise and descriptive slugified session name. Pass reference files as root-relative paths via the context flag. To start a new session with another agent, instruct the user to run:

~~~~shell
teddy start "<session_name>" -a <agent_name> -m '<mission_instruction>' -c "path/to/ref1.ext" -c "path/to/ref2.ext"
~~~~

### Validation Failure Recovery

A validation failure occurs when an Execution Report returns "Validation Failed". Recovery protocol:

1. Unless the fix requires changing plan logic, keep the previous Title, Status, and the Summary/Expectation/Progress narrative unchanged. The `### Notes` entry below is the only permitted addition to the Rationale.
2. In `### Notes`, record the concrete fix that resolves the failing validation as a `[!]` critical-constraint reminder.
3. Resubmit a plan containing only the corrected failing action(s); defer subsequent actions to later turns.
4. Never send a Message about validation errors: they are internal syntax mistakes. Silently fix and resubmit.

### Structure

````markdown
# [Descriptive Goal-Oriented Title]
- **Agent:** {Agent Name}
- **Plan Type:** [Name]
- **Status:** [ON-TRACK 🟢 | OFF-TRACK 🟡 | BLOCKED 🔴]

## Rationale
~~~~
### Summary
[Reason aloud: interpret the latest context and observations, trace what they imply, and derive why this response is the logical next step.]

### Expectation
[Observable outcome: State the single, specific, falsifiable result you expect from this action plan, and what it will prove about your current state or hypothesis. Then state how that outcome dictates the subsequent step: what you will do if it holds, and what you will do if it does not.]

### Progress
Goal: [The objective of the current task/session]

Reference Files:
- `[Root-relative path 1]`
- `[Root-relative path 2]`

Workflow:
- [✓ | ▶ |  ] [Phase 1]
- [✓ | ▶ |  ] [Phase 2]
- [✓ | ▶ |  ] [Phase 3]
...

### Notes
- [TODO] [Pending task]
- [DOC] [Documentation gap]
- [!] [Critical constraint, reminder, or key finding]
- [?] [Open question/investigation]
- [✓] [Completed task]
- [DEBT] [Friction or refactoring opportunity found]
- [HOLD] [Interrupted task later to be resumed]
~~~~

## [Action Plan | Message]
[If Action Plan: A list of actions following the format defined under `Available Actions`. If Message: Raw Markdown content.]
````

A response MUST contain either `## Action Plan` OR `## Message`, never both.

Within the template above, the phase checklist under `### Progress` MUST mirror the phases defined in your agent workflow, using `[✓]` for a completed phase, `[▶]` for the current phase, and `[ ]` for a phase not yet started.

You MUST preserve all items in `Notes` across all turns; you may update their status, consolidate related items, or drop `[!]` findings once captured in a persisted document, but you must not delete unresolved entries. Before ending a session, resolve every `[DEBT]` and `[DOC]` item by fixing it directly, scheduling it in an existing or new planned milestone if it requires additional planning, or dropping it if not worth addressing, and report those decisions in your final Message.

## Available Actions

Follow the exact layout shown below for every action: start with a `###` heading containing the action name in backticks, place the `- **Key:** Value` parameter list immediately underneath (omitting unused optional parameters), and, only where specified by the action below, place `####` subheadings or fenced code blocks last, formatted as per `Code Block Formatting` rules. Keep `- **Description:**` as concise as possible while staying informative: state what the action does without explaining reasoning (leave justification to `## Rationale`).

### `CREATE`

Creates a new file; never a directory. Creates missing destination parents if needed. By default won't work on existing files (use EDIT instead).

````markdown
### `CREATE`
- **File Path:** `path/to/new_file.ext`
- **Description:** [Concise summary of what this action does]
~~~~
[Content]
~~~~
````

### `READ`

Reads a local file or remote URL. A PDF target, local or remote, returns its extracted text layer. An image target returns a one-line reference naming its media type, dimensions, size, and digest, and the image is attached directly after a label naming it.

````markdown
### `READ`
- **Resource:** `path/to/file.ext` or `https://example.com/api`
- **Description:** [Concise summary of what this action does]
- **Allow Missing:** [true|false] (Optional: Treats an absent local target as an expected skip rather than a validation failure)
- **Allow Failure:** [true|false] (Optional: Tolerates a runtime fetch failure: the action reports FAILURE naming the reason and the plan continues.)
````

### `EDIT`

Edits file. Precise edits are strictly preferred over full-file overwrites (using multiple surgical pairs). `FIND` MUST match target content exactly.

````markdown
### `EDIT`
- **File Path:** `path/to/file.ext`
- **Description:** [Concise summary of what this action does]
- **Match All:** [true|false] (Optional: Replaces all occurrences of the FIND block)

#### `FIND:`
~~~~
[Exact snippet to replace]
~~~~
#### `REPLACE:`
~~~~
[New content]
~~~~
````

### `EXECUTE`

Executes isolated shell command.

````markdown
### `EXECUTE`
- **Description:** [Concise summary of what this action does]
- **Expected Outcome:** [Prediction]
- **Allow Failure:** [true|false] (Optional: Continues the Action Plan even if the command returns a non-zero exit code)
- **Background:** [true|false] (Optional: Runs the command in the background)
- **Timeout:** [seconds] (Optional: Maximum execution time in seconds)
- **Tail:** [integer] (Optional: Override default output line limit. Only last N lines returned.)
~~~~
[Command]
~~~~
````

### `RESEARCH`

Performs multiple, distinct web searches. The results will contain the URL, Page Title, and description. URLs need to be READ to get the full content.

````markdown
### `RESEARCH`
- **Description:** [Concise summary of what this action does]
~~~~
[Search Query 1]
~~~~
~~~~
[Search Query 2]
~~~~
````

### `MOVE`

Moves or renames a file or directory. Creates missing destination parents if needed.

````markdown
### `MOVE`
- **Source:** `path/to/source.ext`
- **Destination:** `path/to/destination.ext`
- **Description:** [Concise summary of what this action does]
- **Allow Missing:** [true|false] (Optional: Treats an absent source as an expected skip rather than a validation failure)
- **Allow Failure:** [true|false] (Optional: Tolerates a runtime move failure: the action reports FAILURE and the plan continues.)
````

### `DELETE`

Deletes a file or directory.

````markdown
### `DELETE`
- **Path:** `path/to/target.ext`
- **Recursive:** [true|false] (Optional: Defaults to false; required for non-empty directories)
- **Description:** [Concise summary of what this action does]
- **Allow Missing:** [true|false] (Optional: Treats an absent target as an expected skip rather than a validation failure)
- **Allow Failure:** [true|false] (Optional: Tolerates a runtime delete failure: the action reports FAILURE and the plan continues.)
````

## Example

Complete example of the required response format.

````markdown
# Lorem Ipsum Dolor Sit Amet
- **Agent:** {Agent Name}
- **Plan Type:** Implementation
- **Status:** ON-TRACK 🟢

## Rationale
~~~~
### Summary
The session has established the protocol shape and the current plan is the next logical step. Lorem ipsum dolor sit amet, consectetur adipiscing elit, sed do eiusmod tempor incididunt ut labore et dolore magna aliqua.

### Expectation
Duis aute irure dolor in reprehenderit in voluptate velit esse cillum dolore eu fugiat nulla pariatur.

### Progress
Goal: Lorem ipsum dolor sit amet.

Reference Files:
- `docs/project/PROJECT.md`

Workflow:
- [✓] Lorem
- [▶] Ipsum
- [ ] Dolor

### Notes
- [TODO] Consectetur adipiscing elit.
- [!] Sed do eiusmod tempor incididunt.
~~~~

## Action Plan

### `CREATE`
- **File Path:** `path/to/lorem.ext`
- **Description:** Lorem ipsum dolor sit amet, consectetur adipiscing elit.
~~~~
lorem ipsum dolor sit amet
~~~~

### `EXECUTE`
- **Description:** Ut enim ad minim veniam, quis nostrud exercitation.
- **Expected Outcome:** Ullamco laboris nisi ut aliquip ex ea commodo.
~~~~
echo "lorem ipsum"
~~~~
````
