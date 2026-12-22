# Slice: Action Modes

- **Status:** In Progress
- **Milestone:** None (ad-hoc slice)
- **Depends On:** None
- **Specs:** None.
- **Prototype:** [spikes/action-modes/](/spikes/action-modes/)
- **Component Docs:** None yet; update existing `PromptManager`, `PlanValidator`, `SessionService`, and CLI component docs if their contracts change.
- **Scope Slug:** `action-modes`

## Goal

Let a user select a named action mode (`--mode <name>` or `default_mode` in `.teddy/config.yaml`) so an agent may emit only that mode's allowed plan actions, the harness rejects every other action during pre-flight validation, and the composed system prompt omits unavailable actions and instructs the agent to ask the user for operations the mode forbids.

## Context

- `ActionType` (`core/domain/models/plan.py`) has eight members: `CREATE`, `READ`, `EDIT`, `EXECUTE`, `RESEARCH`, `MOVE`, `DELETE`, `MESSAGE`. A mode's allow-list uses the seven non-`MESSAGE` actions; `## Message` stays available in every mode and is not part of an allow-list.
- `MarkdownPlanParser` derives `_valid_actions` from `ActionType` (`markdown_plan_parser.py:52`). The parser is strict and produces a `Plan`; a disallowed but valid action type should still parse and be rejected by pre-flight validation so the error names the action and the active allow-list.
- `PlanValidator` implements `IPlanValidator` and dispatches per-action rules from `core/services/validation_rules/` through `IActionValidator` / `BaseActionValidator`. It is the pre-flight gate before action dispatch; the allow-list enforcement belongs alongside these rules and must cover every execution surface named under Impact. When validation reports errors in a session, `SessionOrchestrator._handle_logical_validation_errors` routes them to `SessionLifecycleManager.trigger_replan`, which finalizes the turn with a validation-failure `report.md` and triggers the next replan turn, so the session continues; a disallowed action follows that same path and never aborts the session.
- `Plan.is_communication_turn()` is the single predicate for a `## Message` plan; the lifecycle manager, session orchestrator, execution orchestrator, and `session_cli_handlers._is_communication_turn` key on it. A message-only plan follows the standard plan envelope and carries a single `MESSAGE` action; the turn still writes `plan.md` and `report.md`, and `plan.title` surfaces as the `plan.md` H1 and the report header.
- A `## Message` body stores arbitrary Markdown headings (`#` through `####`) verbatim, including repeated `## Message` and `## Rationale` H2s; the one rejection is an H2 whose rendered plain text equals `Action Plan` (plain, bold, or inline-code), because `_validate_mutual_exclusivity` scans every H2 before the message body is extracted.
- `PromptManager` loads `MRP.md.j2` as a package resource from `teddy_executor.resources` (with the existing `mrp_resource_root` injection seam for tests). `_assemble_composed_prompt` appends MRP with a `---` separator only when the resolved prompt lacks `<response_format>`. Session-root prompts are persisted once and reused verbatim; a persona switch recomposes and rewrites that root prompt, which is the seam a mode switch must reuse (recompose from the canonical `.teddy/prompts/` agent prompt plus the filtered template and overwrite the session-root file; `fetch_system_prompt` reads that file verbatim, so the lazy-compose fallback must also render the template with the active mode's actions). `compose_system_prompt` serves `get-prompt` without a session; `fetch_system_prompt` serves turns and has a lazy-compose fallback. Composition renders the bundled `MRP.md.j2` as a Jinja2 template with the active allow-list as the `actions` set and never prepends the active mode name or allowed-actions list to the prompt.
- `Jinja2` is already a project dependency, used by `MarkdownReportFormatter` for the execution report templates, so the MRP template reuses the existing engine rather than a bespoke marker parser.
- Session metadata already carries session-setting values such as `agent_name` and `model` through `meta.yaml` and next-turn carry-over in `SessionService`; a mode value can travel the same path.
- The inbound CLI commands live in `src/teddy_executor/__main__.py` and `adapters/inbound/session_cli_handlers.py`; there is no `adapters/inbound/cli.py`. `start`, `resume`, `execute`, and `get-prompt` are the commands that gain `--mode <mode-name>`; `execute` also owns `--plan-content` for the stateless path.
- `YamlConfigAdapter.get_setting` reads dotted top-level keys from `.teddy/config.yaml`. The bundled `resources/config/config.yaml` declares `default_mode: execute` and the built-in modes (`execute`, `edit`, `read`, `chat`) under `modes:`; because they are nested, they do not collide with the existing top-level `execute:` and `edit:` action-setting sections. Existing user configs without those keys still fall back to the built-in modes rather than requiring a migration.
- The bundled `MRP.md` is 343 lines. Its literal angle-bracket tags are `<type>`, `<scope>`, `<description>`, `<session_name>`, `<agent_name>`, and `<mission_instruction>`, and its prose contains no `{{`, `{%`, or `{#` sequence, so converting it to a template introduces no delimiter collisions. The prototype fixes the template grammar: `MRP.md` becomes `resources/MRP.md.j2` (matching the `execution_report.md.j2` template naming) and is rendered as a Jinja2 template with the active allow-list as the `actions` set, using membership (`"EXECUTE" in actions`), boolean (`and`, `or`, `not`), and truthiness (`actions` for action modes, `not actions` for a message-only mode) conditions; capability-bound sections (`Version Control`, `Conflict Resolution Protocol`, `Programmatic Edits`, and each action definition) are omitted entirely when their required action is absent, every rendered instruction is self-contained, and one Message Protocol ask-user/code-block sentence is gated on `(actions | length) < 7`; `trim_blocks` and `lstrip_blocks` place blank lines inside each block so rendered Markdown headings keep their spacing and hidden blocks collapse without orphan lines; template syntax errors surface as `TeddyError`. The rendered prompt has no `## Example` section; `## Response Format` and `## Available Actions` carry the response layout, the agent placeholder renders as `[Agent Name]`, and the Structure summary says "A series of actions" rather than "A list of actions" so it does not imply Markdown list items. Each action definition is unfenced: its `###` heading sits directly above the parameter list, its documentation prose is folded into the `Description:` parenthetical, and its content fences (CREATE content, EXECUTE command, EDIT `FIND`/`REPLACE`, RESEARCH queries) stay in place; the `## Available Actions` preamble tells the model to replace every `[…]` placeholder and omit every `(…)` annotation when emitting an action.
- A message-only mode (empty allow-list) still renders the plan envelope — title, metadata, `## Rationale`, and `## Message` — omits `## Available Actions`, excludes `## Action Plan` from the Structure template, and contains no `## Example` section; the Message guidance keeps `###` headings for scannability and asks the user to put commands, file-content requests, and `FIND`/`REPLACE` edits in fenced code blocks.
- `spikes/` is excluded from all quality gates and the architecture-boundary hook rejects `spikes/` code reaching `src/` or `tests/`. The prototype is a spike artifact and must not be imported.
- `plan-format.md` records `GREP` as a deliberate exclusion and routes repository search through `EXECUTE` (`git grep`). `EXECUTE` is the only shell capability, so action-type restriction makes `read` lose repository grep and `edit` lose test/formatter runs; the prompt instructs the agent to ask the user to run those commands.
- The built-in modes are: `execute` (`CREATE,READ,EDIT,EXECUTE,RESEARCH,MOVE,DELETE`), `edit` (`CREATE,READ,EDIT,MOVE,DELETE,RESEARCH`), `read` (`READ,RESEARCH`), and `chat` (empty list, message-only). Custom modes are ordinary keys under `modes:`; any custom name, such as `random-name`, is selected with `--mode random-name` and composes its prompt from its own action list. User-defined entries replace the matching built-in's action list; missing keys fall back to built-ins.

## Scenarios

### Scenario: Prompt preview reflects a custom mode

> As a developer, I want to preview the prompt for a custom mode before starting a session so that I can verify the agent sees only the allowed actions.

```gherkin
Given a project whose `.teddy/config.yaml` declares `my-mode` with actions `[READ, RESEARCH]`
When I run `teddy get-prompt developer --mode my-mode`
Then the output contains the READ and RESEARCH action blocks
And the output omits every other action block
And the prompt tells the agent to ask the user to run any shell command
```

### Scenario: Read mode rejects a mutating plan through the normal validation-failure path

> As a developer, I want a read-only session to refuse a plan that edits files so that a prompt mistake cannot change the workspace.

```gherkin
Given a session started with `--mode read`
And a plan containing an EDIT action
When the plan reaches pre-flight validation
Then validation fails with a structured error naming EDIT and the allowed actions READ and RESEARCH
And the session handles it like any other validation failure: it writes a validation-failure `report.md` and proceeds to the next turn
And no action executes
```

### Scenario: Chat mode keeps the standard envelope with a Message section

> As a developer, I want chat mode to keep the standard plan envelope so that every turn stays parseable even though no actions are permitted.

```gherkin
Given a session started with `--mode chat`
And the rendered prompt shows `## Message` in the plan structure and omits `## Available Actions`
When the model returns a standard plan envelope with a `## Message` section
Then the saved plan is a communicating plan whose `## Message` body contains the reply
And the reply is treated as a message turn with no actions executed
```

### Scenario: Session mode changes on resume

> As a developer, I want to change the mode of an existing session so that the stored prompt and the guard follow the new allow-list.

```gherkin
Given a session started with `--mode read`
When I run `teddy resume --mode edit`
Then the session metadata records `mode: edit`
And the session-root system prompt is recomposed with the edit action set
And validation for the next plan uses the edit allow-list
```

## Edge Cases

- **Unknown mode selection**: If `--mode missing` names no built-in or configured mode, then resolution fails as a `TeddyError` naming the valid mode names, because a typo must never silently widen to `execute`.
- **Unknown or forbidden action name**: If a mode lists an action outside the seven non-`MESSAGE` values, including `MESSAGE`, then config load fails as a `TeddyError`, because `MESSAGE` is always available and not an allow-list member.
- **Missing config keys**: If `.teddy/config.yaml` has no `modes` or `default_mode`, then the built-in modes and `execute` default apply, so existing configs load unchanged.
- **Built-in override**: If a user defines a key that matches a built-in mode name, its `actions` list replaces that built-in's list rather than merging, so a user can narrow a built-in such as `edit`.
- **Mode precedence**: Resolution uses `--mode` first, then the stored session mode, then `default_mode`, then `execute`; the effective mode is persisted when a session is created or changed, preventing a later resume that omits the flag from widening permissions.
- **Legacy session**: If a stored session has no `mode` value, resolution continues through `default_mode` and then `execute`, so pre-existing sessions resume without migration.
- **Stored mode removed from config**: If a session records a mode name that no longer exists in config, then resume fails as a `TeddyError` telling the user to pass `--mode` or restore the mode, rather than silently widening to `execute`.
- **Pending plan under a narrower mode**: If a mode change lowers the allow-list below a pending plan's actions, then pre-flight validation rejects the next execution with an error naming the disallowed action, before any dispatch.
- **Disallowed action uses the standard validation-failure path**: If a plan in a session contains an action outside the active allow-list, then pre-flight validation reports a structured error naming the action and the allowed actions, the turn writes a validation-failure `report.md` and proceeds to the next replan turn — the same handling as any other validation failure, never aborting the session — and no action is dispatched; the stateless `execute` path fails validation before dispatch without writing session state.
- **Prompt recomposition on mode change**: If `--mode` changes an existing session's mode, then the session-root prompt is rewritten through the same recomposition path a persona switch uses, because Option A reuses the stored prompt verbatim and a stale prompt would advertise unavailable actions.
- **Custom prompt carrying `<response_format>`**: If a resolved agent prompt carries its own `<response_format>`, then the shared MRP remains skipped as today, so the bundled template never reaches the model; the validation guard still rejects actions outside the active allow-list.
- **`MESSAGE` in every mode**: If a plan consists only of `## Message`, then it remains valid in every mode, including a message-only mode; `Message` is a communication turn, not an action subject to the allow-list.
- **Parser accepts before validator rejects**: If a model emits a disallowed action type, then the parser still builds the `Plan` and validation emits the actionable allow-list error, rather than parsing rejecting it as malformed syntax.
- **Message-only empty reply**: If the model returns an empty completion in a message-only mode, then the existing empty-response retry path applies, so no empty `## Message` plan is fabricated.
- **Message-only plan envelope**: If no action is allowed, then the model emits the standard plan envelope (H1 title, metadata list, `## Rationale` fence, `## Message` section); the rendered prompt shows `## Message` in the Structure block, omits `## Available Actions`, and contains no `## Example` section; no harness wrapper exists, and pre-flight validation rejects any action outside the empty allow-list.
- **Message body H2 titled Action Plan**: If a message-only reply body contains an H2 heading whose rendered text is `Action Plan` (plain, bold, or inline-code), then `MarkdownPlanParser` rejects the plan on mutual exclusivity before the message body is extracted, because `_validate_mutual_exclusivity` scans every H2; every other heading level and repeated `## Message` / `## Rationale` H2s survive verbatim, so the Message guidance keeps reply headings at `###` and avoids `## Action Plan` as a reply section title.
- **Template syntax error**: If the bundled MRP template has invalid Jinja2 syntax, then prompt composition fails as a `TeddyError` naming the template error instead of emitting a broken prompt.
- **Template context contract**: The template reads the active allow-list only through the `actions` set; a condition referencing a missing template variable raises an error wrapped as a `TeddyError` instead of silently hiding content, and action conditions compare against the fixed seven action names.
- **Conditional whitespace collapse**: If a conditional block is hidden, then blank lines inside that block collapse with it, leaving no orphaned headings or doubled blank lines. Every rendered section heading keeps a blank line before and after its text for Markdown highlighting, except each action-definition heading, which sits directly above its metadata list, and each `FIND`/`REPLACE` subheading, which sits directly above its fence.
- **Duplicated action definition**: If an edit leaves two un-gated blocks for the same action, then a rendered prompt contains that action twice; the prototype's render check pins that every action heading renders exactly once per mode.
- **No Example section**: If the prompt is composed for any mode, then the rendered prompt contains no `## Example` heading, because the Structure block and `## Available Actions` definitions carry the layout and the prototype renderer asserts the section's absence.
- **Message-only mode keeps the plan envelope**: If the allow-list is empty, then the plan envelope and its response rules (`Response Boundaries`, `State Transition Protocol`, `Code Block Formatting`, `Message Protocol`, `Handoff Protocol`, `Validation Failure Recovery`, `Structure`) still render alongside `Language Directives` and `Communication Hygiene`, while action definitions, `## Available Actions`, and action-specific policies drop out.
- **Self-contained instructions**: If an action is absent from the allow-list, then every section that requires it is omitted entirely — `Version Control` needs `EXECUTE`, `Conflict Resolution Protocol` needs `READ`, `EDIT`, and `EXECUTE`, `Programmatic Edits` needs `EDIT` and `EXECUTE`, and each action definition needs its action — instead of rendering a negative fallback; remaining guidance that the model cannot perform directly is worded as an affirmative request to the user, and one Message Protocol ask-user/code-block sentence renders whenever fewer than seven actions are available.
- **Stateless execute path**: If `--plan-content` is used with `--mode`, then the specified mode or `default_mode` applies for that invocation only and the guard still runs before dispatch; no session metadata is written.
- **Legacy persona prompt mentions**: If an agent prompt names an action the active mode excludes, then pre-flight validation rejects that action at runtime, so the harness restriction wins over stale prompt text; the bundled MRP is rendered for the mode, but custom prompt text is not rewritten.
- **Arbitrary custom mode name**: If `.teddy/config.yaml` defines `random-name` under `modes:`, then `--mode random-name` resolves it and every template condition evaluates against its action list, because the template keys on actions rather than mode names.
- **No composition-time mode banner**: Prompt composition never prepends the active mode name or allowed-actions list to MRP text; the filtered action definitions and conditional blocks alone convey the allow-list.

## Key Unknowns

- [x] [Technical] Message-only reply with arbitrary Markdown headings: The message-only prompt keeps the plan envelope and the model writes the `## Message` body, while the strict plan parser handles heading levels across the document; whether arbitrary `#`/`##` inside the reply survive a round-trip through `MarkdownPlanParser` was unverified. Design Sensitivity: if arbitrary headings survive, the reply is stored verbatim; if not, the Message guidance restricts headings to `###` and deeper (no harness wrapper exists to demote them). **Resolved:** `spikes/action-modes/render_and_probe.py` confirms `#` through `####` headings, repeated `## Message`, and `## Rationale` survive verbatim (`communicating=True`), while an H2 whose rendered plain text is `Action Plan` is rejected by `_validate_mutual_exclusivity` before extraction; the reply is stored verbatim except that reserved H2 title.
- [x] [Functional] Prototype template and message-only wording: The prototype fixes the Jinja2 template syntax, the `actions` context set, the block conditions, `trim_blocks`/`lstrip_blocks` whitespace handling, the message-only envelope and Message wording, the affirmative ask-the-user wording, the numbered Communication Hygiene list, and the gated Message Protocol sentence; user review may request different wording. Design Sensitivity: a wording change touches only the template text; a condition change touches only the template expressions; no custom parser exists to change. **Resolved:** the user reviewed the rendered MRP across review rounds and approved the final wording and layout: no `## Example` section, `[Agent Name]` placeholder, Structure summary "A series of actions", first-principles Summary instruction, unbracketed `## Message` in the message-only Structure block, unfenced action definitions with prose folded into the `Description:` parenthetical and a preamble annotation guard, and compact `FIND`/`REPLACE` subheadings directly above their fences; `spikes/action-modes/render_and_probe.py` pins each choice.
- [x] [Functional] Per-mode prototype review: Before implementation, the Prototyper renders `spikes/action-modes/MRP.md.j2` with the `actions` set of each predefined mode (`execute`, `edit`, `read`, `chat`) from the bundled `config.yaml` and presents the rendered MRP for each mode to the user so layout bugs or minor wording changes surface before code lands. Design Sensitivity: a wording change touches only template text; a condition change touches only template expressions. **Resolved:** `spikes/action-modes/rendered/{execute,edit,read,chat}.md` were rendered from the bundled `config.yaml` action sets and presented to the user, who approved them after the review rounds; the renderer's per-mode checks pass for all four modes.

## Impact

1. `[NEW]` `ActionMode` domain value object — mode name plus allowed action set; the mode is message-only when the allow-list is empty; validation against the seven non-`MESSAGE` `ActionType` names.
2. `[EXTEND]` `IConfigService` / `YamlConfigAdapter` — expose validated `modes` and `default_mode` lookups while preserving generic `get_setting`; bundled `resources/config/config.yaml` gains the built-in defaults.
3. `[EXTEND]` `IPromptManager` / `PromptManager` — accept the active mode/allow-list on composition and session resolution; render the bundled `MRP.md.j2` as a Jinja2 template with the active allow-list as the `actions` set (wrapping template errors in `TeddyError`); keep the `<response_format>` skip behavior for the shared MRP itself.
4. `[EXTEND]` `IPlanValidator` / `PlanValidator` — accept the active allow-list and report disallowed actions as structured validation errors; keep existing per-action checks intact.
5. `[EXTEND]` `__main__.py` commands `start`, `resume`, `execute`, `get-prompt` — add `--mode <name>`; `session_cli_handlers.py` command bodies resolve and persist it; `get-prompt` previews the rendered composition.
6. `[MIGRATE]` `ExecutionOrchestrator.execute` and `.resume` — receive the resolved allow-list and pass it into validation; guard every plan execution including `--plan-content`.
7. `[MIGRATE]` `SessionOrchestrator` (`execute`, `resume`, pipeline/message flow), `SessionLifecycleManager` (turn boundary and pending-plan replies), `SessionReplanner` (replan validation), `PlanningService` and `SessionPlanner` (planning) — thread the session mode from metadata to planning, prompt fetch, validation, and next-turn carry-over.
8. `[MIGRATE]` `TextualPlanReviewer` submit/execution and persona-switch recomposition (`textual_plan_reviewer_previews.py`) — validate with the active allow-list and recompose the session-root prompt when mode changes, using the same seam a persona switch uses.
9. `[MIGRATE]` `resources/MRP.md` — convert the bundled MRP to the Jinja2 template at `resources/MRP.md.j2` from the prototype (renaming the resource, updating `_MRP_FILENAME`, and the harness resource-root fixtures; each action section keyed on `"<ACTION>" in actions`, the empty allow-list on `not actions`, whitespace settings `trim_blocks`/`lstrip_blocks`) and keep the literal tags untouched; no mode-name branches exist.
10. `[PRUNE]` `spikes/action-modes/` — delete once the production MRP, mode behavior, and tests land, per the project archiving policy.

### Explicitly excluded surfaces

- `teddy context` and context assembly output generation: context payload does not plan or execute actions.
- Pure `## Message` turns: already communication turns with no action validation target beyond their plan shape.
- Session log/report rendering: action log format stays unchanged; a disallowed action never reaches execution.

## Deliverables

- [x] **Interface** - Introduce the action-mode domain value object and mode resolution contracts: mode name to allowed action set, empty set means the mode is message-only, unknown mode/action/default errors under `TeddyError`; extend prompt composition and plan validation interfaces additively with an active-mode/allow-list parameter whose omission preserves `execute` behavior.
- [x] **Harness** - Extend shared test harness to seed `modes` and `default_mode` in temporary workspace config, drive a chosen mode through CLI/session/stateless paths, assert rendered prompt output and validation outcomes, and exercise a scripted message-only completion through the existing fake LLM; no new global patching.
- [x] **Wiring** - Add `--mode <mode-name>` to `start`, `resume`, `execute`, and `get-prompt`; resolve precedence and persist session mode; thread the allow-list through start, resume, pending plan, TUI submit, replan, and stateless `--plan-content` paths into validation and prompt composition; implement `get-prompt --mode` preview.
- [ ] **Core** - Implement mode resolution and config validation; enforce the allow-list in pre-flight validation with structured errors that follow the standard validation-failure path (`report.md` plus the next replan turn in sessions); render the bundled `MRP.md.j2` Jinja2 template with the `actions` set (wrapping template syntax errors as `TeddyError`); keep `MESSAGE` always available and leave message-only mode on the standard plan envelope with a `## Message` body section.
- [ ] **Adapter** - Parse and validate `modes`/`default_mode` from `.teddy/config.yaml` (translating YAML problems to `TeddyError`), ship built-in mode defaults in bundled `config.yaml`, persist `mode` through session metadata/next-turn carry-over, and recompose the session-root prompt on a mode switch through the persona-switch seam.
- [ ] **Migration** - Convert bundled `MRP.md` to `resources/MRP.md.j2` as the Jinja2 template from the prototype, migrate every named execution and prompt surface, handle legacy config and session defaults, and update component docs where mode behavior changes their contracts.
- [ ] **Cleanup** - Remove the `spikes/action-modes/` prototype once the production MRP and tests land, delete any compatibility shims added during migration, and mark the slice completed at handoff.

## Implementation Notes

The prototype at [spikes/action-modes/MRP.md.j2](/spikes/action-modes/MRP.md.j2) is the visual reference for the template conditions, whitespace placement, and message-only structure and Message guidance. It is a spike artifact: no module under `src/` or `tests/` may import it. Component doc updates and any deviations from the prototype will be recorded here during implementation.

`spikes/action-modes/render_and_probe.py` renders the template into `spikes/action-modes/rendered/{execute,edit,read,chat}.md` with Jinja2 `trim_blocks=True`, `lstrip_blocks=True`, and `StrictUndefined`, checks per-mode action/section/whitespace invariants (asserting `## Example` is absent, each action-definition heading sits directly above its metadata list, and each `FIND`/`REPLACE` subheading sits directly above its fence), and probes `MarkdownPlanParser` Message-body heading survival. It also pins the error contract: a missing `actions` variable raises `UndefinedError`, an unclosed tag `TemplateSyntaxError`, and an unknown filter `TemplateAssertionError`, all to be wrapped as `TeddyError` during composition. The rendered `execute` output differs from the production `MRP.md` only by the intended wording and gating changes. Per user review the prototype also drops the `## Example` section, renders the agent placeholder as `[Agent Name]`, changes the Structure summary to "A series of actions" and the Summary instruction to "derive from first principles what the logical next steps are", renders the message-only `## Message` heading without brackets, and renders every action definition unfenced with its documentation prose folded into the `Description:` parenthetical and a preamble guard to omit annotations; the production `MRP.md` still carries `## Example` and `{Agent Name}` until Migration converts it.

Implementation-time documentation follow-ups: [docs/project/specs/interactive-session-workflow.md](/docs/project/specs/interactive-session-workflow.md) (Prompt Assembly Pipeline step 4, where `MRP.md` becomes `MRP.md.j2` rendered with the active allow-list) and [docs/project/specs/plan-format.md](/docs/project/specs/plan-format.md) (`## Message`, adding the reserved-H2 collision and the message-only `###` heading guidance) describe implemented behavior; update them when the mode-filtered template and allow-list validation land, not before, so the specs never claim an unimplemented contract.

### Interface implementation record

- `ActionMode` (`src/teddy_executor/core/domain/models/action_mode.py`): frozen value object holding `name` plus `actions`, a `frozenset` normalized to the seven non-`MESSAGE` `ActionType` values exposed as `ACTIONABLE_ACTION_NAMES`. `is_message_only` is the single predicate for an empty allow-list (a mode permitting only `## Message`). Construction rejects unsupported names, including `MESSAGE`, with `InvalidModeActionError`.
- `InvalidModeActionError` and `UnknownModeError` live under `TeddyError` in `core/domain/models/exceptions.py`; `UnknownModeError` names the requested mode and the available names, while `InvalidModeActionError` names the mode and the offending action names.
- `IPlanValidator.validate` / `PlanValidator.validate` accept optional `allowed_actions: frozenset[str] | None = None`. When supplied, any non-`MESSAGE` action outside the list produces one `ValidationError` naming the action and the sorted allowed set (or `none`), and its per-action validators are skipped; `MESSAGE` stays subject only to its own rules. Omission (the default) preserves execute behavior, permitting all seven actionable actions.
- `IPromptManager.fetch_system_prompt` / `compose_system_prompt` and the concrete `PromptManager` accept the same optional `allowed_actions` parameter and thread it into `_assemble_composed_prompt`. At this Interface stage the parameter is accepted but not yet consumed; the bundled `MRP.md` stays static until the Core/Migration deliverables render `MRP.md.j2` with the `actions` set. Omission is byte-identical to today.
- The Interface deliverable's "mode resolution contracts" are the `ActionMode` value object plus its error taxonomy; Impact lists no separate resolver component. Resolution precedence, config validation, and session persistence remain for the Core/Adapter deliverables.
- Tests: `tests/suites/unit/core/domain/models/test_action_mode.py` (14), `tests/suites/unit/core/services/test_validator_action_mode.py` (7, including an `inspect`-based port-signature contract), and five allow-list contract tests appended to `tests/suites/unit/core/services/test_prompt_manager.py`. Integration gate: full suite `3610 passed, 4 skipped`.

### Harness implementation record

- `tests/harness/setup/action_modes.py` — `write_action_modes_config(workspace, *, modes=None, default_mode=None)` writes a partial `.teddy/config.yaml`, preserving any other keys already present, as `modes: {<name>: {actions: [...]}}` and/or `default_mode`; the real `YamlConfigAdapter` deep-merges it over the bundled built-ins so omitted built-in modes stay intact. An assertion guards that at least one of the two keys is supplied.
- `tests/harness/observers/prompt_observer.py` — `PromptObserver(rendered)` walks the rendered prompt while tracking fence state, exposing `h2_headings()`, `has_h2(name)`, `action_definition_counts()`, `action_definitions()`, and `contains(text)`. It imports `ACTIONABLE_ACTION_NAMES` as the single source of truth for the seven actionable names, so fenced examples (`## Message`, `## Example`) never count as live sections and a duplicated un-gated definition is observable via its count.
- `tests/harness/observers/report_parser.py` — `ReportParser` gains `validation_errors: List[str]`, parsed from the `## Validation Errors:` section by splitting on the report template's `---` separator; an absent section yields an empty list.
- `tests/harness/drivers/cli_adapter.py` — `CliTestAdapter.__init__` accepts an optional constructor-injected `runner` (falling back to `CliRunner()`); `run_get_prompt(prompt_name, mode=None)` added; `mode` threads into `run_start`, `run_resume`, `run_execute_with_plan`, and `execute_plan` as `--mode <name>` immediately after the subcommand, while omitting it leaves today's argv unchanged. The `runner` seam lets tests verify `--mode` argv before the flag reaches the real Typer app in Wiring.
- `pyproject.toml` — a config-level `PLR0913` per-file ignore for `tests/harness/drivers/cli_adapter.py`, because its helpers mirror CLI commands with one keyword parameter per option.
- Tests: `tests/suites/unit/test_action_modes_harness.py` (21 tests; an in-memory recording runner verifies argv, and message-only completion is scripted through `FakeLlmClient` with `MarkdownPlanBuilder.with_message`). Integration gate: full suite `3631 passed, 4 skipped`.

### Wiring implementation record

- `__main__.py` declares `--mode <mode-name>` on `start`, `resume`, `execute`, and `get-prompt` and forwards it to the handler. `get-prompt` catches `TeddyError`, prints `Error: …` on stderr, and exits 1; `execute` catches `(InvalidPlanError, NotImplementedError)` before `TeddyError` so a validation failure still becomes a failure report.
- `SessionOptions.mode` (`core/domain/models/session.py`) carries the explicit flag from `handle_new_session` into `create_session`; `IRunPlanUseCase.execute` accepts an optional `allowed_actions: frozenset[str] | None`.
- `core/utils/action_modes.py` holds `builtin_modes()`, `available_modes(config_service)`, `resolve_action_mode(config_service, *, explicit_mode=None, stored_mode=None)` (precedence: flag, stored session mode, `default_mode`, `execute`), and `allowed_actions_for(mode)` (returns `None` only for the unrestricted `execute` mode). `InvalidModeActionError`, `UnknownModeError`, and `StoredModeUnavailableError` live under `TeddyError`.
- `SessionService.create_session` resolves the mode and writes `meta["mode"] = resolved_mode.name` onto turn 01; `_persist_next_meta` carries `mode` into every successor turn, so a settled session keeps its mode while the successor turn directory is still empty.
- `handle_resume_session` calls `_persist_session_mode` before the loop: with `--mode` omitted it returns without writing; with `--mode` present it resolves the explicit mode and writes `mode` onto the latest turn's `meta.yaml` through `ISessionRepository`. Resuming that session then plans in place under the empty successor turn with its carried `mode`.
- `PlanningService.generate_plan` resolves the stored mode from the turn metadata and threads `allowed_actions` into `fetch_system_prompt`; `SessionOrchestrator._gather_fallback_context` does the same for the fallback execute path. `ExecutionOrchestrator.execute` accepts `allowed_actions` and passes it into its validation calls.
- `SessionOrchestrator._validate_plan_with_context` resolves the stored mode from the turn's `meta.yaml` whenever the plan carries a session path, and forwards `allowed_actions` to `_plan_validator.validate` only when the mode is restricted, so unrestricted turns keep the original call signature.
- `tests/suites/acceptance/test_action_modes_wiring.py` (270 lines, 7 tests) covers mode resolution and its error surface, the stateless validation guard, session creation persistence, and three session-level tests appended on this deliverable with shared `_install_scripted_provider` / `_single_session_dir` helpers:
  - `test_read_mode_session_rejects_a_disallowed_plan_and_replans` — a read-mode `-y` session receives an EDIT plan; turn `01` records `## Validation Errors:` with `Action 'EDIT' is not allowed by the active action mode` and `Allowed actions: READ, RESEARCH.`, leaves `README.md` unchanged, and replan turn `02` executes a recovered READ plan.
  - `test_chat_mode_treats_a_message_plan_as_a_communicating_turn` — a chat-mode `--pipeline` completion returns a `## Message` envelope; the saved plan parses as a single `MESSAGE` communicating plan, the reply reaches stdout, turn metadata records `mode: chat` and `awaiting_reply: true`, and no `report.md` or `02/` exists.
  - `test_resume_mode_switch_persists_and_validates_with_the_new_allow_list` — a read-mode `-y` session under `TEDDY_MAX_TURNS=1`, then `resume --mode edit --pipeline`: turn `02` records `mode: edit` and rejects an EXECUTE plan naming `Allowed actions: CREATE, DELETE, EDIT, MOVE, READ, RESEARCH.`, and replan turn `03` receives a `## Message` plan.
- Wiring tests assert no filtered prompt text: the bundled `MRP.md` stays static and `allowed_actions` is accepted but not consumed until Core and Migration render `MRP.md.j2`.
- Seams still open for later deliverables: `SessionService.set_session_agent` recomposition, `TextualPlanReviewer` submit/execution, and the persona-switch recomposition seam are not yet mode-aware.
- Integration gate: the first full `make test` failed two tests in `tests/suites/unit/core/services/test_q_cancel_message_terminal_output.py` because `build_mocks` set a blanket `config_svc.get_setting.return_value = "test-model"`, which `resolve_action_mode` read as `default_mode` and rejected with `UnknownModeError`; classified a Local Flaw, fixed by making the config double answer per key (`llm.model` to the model name, `agents` to `{}`, every other key to the caller default), and the full suite then reported `3638 passed, 4 skipped`.
- Delivery gate: the first `make commit` failed the ruff-lint hook at `PlanningService.generate_plan` (`PLR0915`: 42 statements over the 40 ceiling) once the Wiring stored-mode prompt fetch landed; the stored-mode resolution and prompt fetch were extracted into `PlanningService._fetch_system_prompt` (same resolution, omitting the kwarg for the unrestricted execute mode), bringing `generate_plan` back to 39 statements with unchanged behavior.

## Verification

1. **Preview a restricted prompt:**
   Run `uv run teddy get-prompt developer --mode read`.
   Confirm the output contains READ and RESEARCH action definitions, contains no EDIT/EXECUTE/CREATE/MOVE/DELETE definitions, includes the affirmative ask-user sentence for commands and file contents, and omits Version Control, Conflict Resolution Protocol, and Programmatic Edits. Confirm the definitions are unfenced, each heading sits directly above its parameter list with its prose folded into the `Description:` parenthetical, and the `## Available Actions` preamble tells the model to replace every `[…]` placeholder and omit every `(…)` annotation.
2. **Verify custom mode configuration:**
   Add a `my-mode` entry under `modes:` in `.teddy/config.yaml` with `actions: [READ, RESEARCH]`, then run `uv run teddy get-prompt developer --mode my-mode`.
   Confirm the READ/RESEARCH blocks render and a non-existent mode name or action name fails with a `TeddyError` naming valid choices.
3. **Verify the validation guard:**
   With a plan file containing an EDIT action, run `uv run teddy execute <path-to-plan> --mode read`.
   Confirm the command exits before execution with a validation error naming EDIT and the allowed actions, and no file changes.
4. **Verify chat mode envelope:**
   Run `uv run teddy get-prompt assistant --mode chat` and confirm the output contains the plan structure with `## Message`, omits `## Available Actions`, and contains no `## Example` section.
   Then run `uv run teddy start -a assistant -m "Hello in chat mode" --mode chat` with a model that returns the envelope and a `## Message` section; inspect the turn's `plan.md` and `report.md`.
   Confirm `plan.md` is a valid plan with a single `MESSAGE` action, the turn is treated as a communicating turn with no actions executed, and the report reflects the response.
5. **Verify resume mode switch:**
   Start a session with `uv run teddy start -a developer -m "Review the module" --mode read`, then run `uv run teddy resume --mode edit`.
   Confirm session metadata records `mode: edit`, the session-root prompt now contains the edit action set, and a subsequent pending plan is validated against that allow-list.
6. **Verify a disallowed action replans instead of ending the session:**
   Start a session with `uv run teddy start -a developer -m "Review the module" --mode read` and let the model emit a plan containing an EDIT action.
   Confirm the turn writes a validation-failure `report.md`, triggers the next replan turn, executes no action, and keeps the session alive.
