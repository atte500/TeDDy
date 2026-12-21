# Slice: Action Modes

- **Status:** Planned
- **Milestone:** None (ad-hoc slice)
- **Depends On:** None
- **Specs:** None.
- **Prototype:** [spikes/action-modes/MRP.md.j2](/spikes/action-modes/MRP.md.j2)
- **Component Docs:** None yet; update existing `PromptManager`, `PlanValidator`, `SessionService`, and CLI component docs if their contracts change.
- **Scope Slug:** `action-modes`

## Goal

Let a user select a named action mode (`--mode <name>` or `default_mode` in `.teddy/config.yaml`) so an agent may emit only that mode's allowed plan actions, the harness rejects every other action during pre-flight validation, and the composed system prompt omits unavailable actions and instructs the agent to ask the user for operations the mode forbids.

## Context

- `ActionType` (`core/domain/models/plan.py`) has eight members: `CREATE`, `READ`, `EDIT`, `EXECUTE`, `RESEARCH`, `MOVE`, `DELETE`, `MESSAGE`. A mode's allow-list uses the seven non-`MESSAGE` actions; `## Message` stays available in every mode and is not part of an allow-list.
- `MarkdownPlanParser` derives `_valid_actions` from `ActionType` (`markdown_plan_parser.py:52`). The parser is strict and produces a `Plan`; a disallowed but valid action type should still parse and be rejected by pre-flight validation so the error names the action and the active allow-list.
- `PlanValidator` implements `IPlanValidator` and dispatches per-action rules from `core/services/validation_rules/` through `IActionValidator` / `BaseActionValidator`. It is the pre-flight gate before action dispatch; the allow-list enforcement belongs alongside these rules and must cover every execution surface named under Impact.
- `Plan.is_communication_turn()` is the single predicate for a `## Message` plan; the lifecycle manager, session orchestrator, execution orchestrator, and `session_cli_handlers._is_communication_turn` key on it. A freeform-mode plan follows the standard plan envelope and carries a single `MESSAGE` action; the turn still writes `plan.md` and `report.md`, and `plan.title` surfaces as the `plan.md` H1 and the report header.
- `PromptManager` loads `MRP.md.j2` as a package resource from `teddy_executor.resources` (with the existing `mrp_resource_root` injection seam for tests). `_assemble_composed_prompt` appends MRP with a `---` separator only when the resolved prompt lacks `<response_format>`. Session-root prompts are persisted once and reused verbatim; a persona switch recomposes and rewrites that root prompt, which is the seam a mode switch must reuse (recompose from the canonical `.teddy/prompts/` agent prompt plus the filtered template and overwrite the session-root file; `fetch_system_prompt` reads that file verbatim, so the lazy-compose fallback must also render the template with the active mode's actions). `compose_system_prompt` serves `get-prompt` without a session; `fetch_system_prompt` serves turns and has a lazy-compose fallback. Composition renders the bundled `MRP.md.j2` as a Jinja2 template with the active allow-list as the `actions` set and never prepends the active mode name or allowed-actions list to the prompt.
- `Jinja2` is already a project dependency, used by `MarkdownReportFormatter` for the execution report templates, so the MRP template reuses the existing engine rather than a bespoke marker parser.
- Session metadata already carries session-setting values such as `agent_name` and `model` through `meta.yaml` and next-turn carry-over in `SessionService`; a mode value can travel the same path.
- The inbound CLI commands live in `src/teddy_executor/__main__.py` and `adapters/inbound/session_cli_handlers.py`; there is no `adapters/inbound/cli.py`. `start`, `resume`, `execute`, and `get-prompt` are the commands that gain `--mode <mode-name>`; `execute` also owns `--plan-content` for the stateless path.
- `YamlConfigAdapter.get_setting` reads dotted top-level keys from `.teddy/config.yaml`. The bundled `resources/config/config.yaml` declares `default_mode: execute` and the built-in modes (`execute`, `edit`, `read`, `chat`) under `modes:`; because they are nested, they do not collide with the existing top-level `execute:` and `edit:` action-setting sections. Existing user configs without those keys still fall back to the built-in modes rather than requiring a migration.
- The bundled `MRP.md` is 343 lines. Its literal angle-bracket tags are `<type>`, `<scope>`, `<description>`, `<session_name>`, `<agent_name>`, and `<mission_instruction>`, and its prose contains no `{{`, `{%`, or `{#` sequence, so converting it to a template introduces no delimiter collisions. The prototype fixes the template grammar: `MRP.md` becomes `resources/MRP.md.j2` (matching the `execution_report.md.j2` template naming) and is rendered as a Jinja2 template with the active allow-list as the `actions` set, using membership (`"EXECUTE" in actions`), boolean (`and`, `or`, `not`), and truthiness (`actions` for action modes, `not actions` for a freeform mode) conditions; capability-bound sections (`Version Control`, `Conflict Resolution Protocol`, `Programmatic Edits`, and each action definition) are omitted entirely when their required action is absent, every rendered instruction is self-contained, and one Message Protocol ask-user/code-block sentence is gated on `(actions | length) < 7`; `trim_blocks` and `lstrip_blocks` place blank lines inside each block so rendered Markdown headings keep their spacing and hidden blocks collapse without orphan lines; template syntax errors surface as `TeddyError`. The Example section renders in every mode: it gates each of the seven action example blocks (`CREATE`, `READ`, `EDIT`, `EXECUTE`, `RESEARCH`, `MOVE`, `DELETE`) on its own membership so an action mode shows only allowed actions, and a freeform mode renders the same Lorem Ipsum example with `## Message` in place of `## Action Plan`.
- A freeform mode (empty allow-list) still renders the plan envelope — title, metadata, `## Rationale`, and `## Message` — omits `## Available Actions`, excludes `## Action Plan` from the Structure template, and renders the same Lorem Ipsum example with `## Message` in place of `## Action Plan`; the Message guidance keeps `###` headings for scannability and asks the user to put commands, file-content requests, and `FIND`/`REPLACE` edits in fenced code blocks.
- `spikes/` is excluded from all quality gates and the architecture-boundary hook rejects `spikes/` code reaching `src/` or `tests/`. The prototype is a spike artifact and must not be imported.
- `plan-format.md` records `GREP` as a deliberate exclusion and routes repository search through `EXECUTE` (`git grep`). `EXECUTE` is the only shell capability, so action-type restriction makes `read` lose repository grep and `edit` lose test/formatter runs; the prompt instructs the agent to ask the user to run those commands.
- The built-in modes are: `execute` (`CREATE,READ,EDIT,EXECUTE,RESEARCH,MOVE,DELETE`), `edit` (`CREATE,READ,EDIT,MOVE,DELETE,RESEARCH`), `read` (`READ,RESEARCH`), and `chat` (empty list, freeform). Custom modes are ordinary keys under `modes:`; any custom name, such as `random-name`, is selected with `--mode random-name` and composes its prompt from its own action list. User-defined entries replace the matching built-in's action list; missing keys fall back to built-ins.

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

### Scenario: Read mode rejects a mutating plan before execution

> As a developer, I want a read-only session to refuse a plan that edits files so that a prompt mistake cannot change the workspace.

```gherkin
Given a session started with `--mode read`
And a plan containing an EDIT action
When the plan reaches pre-flight validation
Then validation fails with a `TeddyError` naming EDIT and the allowed actions READ and RESEARCH
And no action executes
```

### Scenario: Chat mode keeps the standard envelope with a Message section

> As a developer, I want chat mode to keep the standard plan envelope so that every turn stays parseable even though no actions are permitted.

```gherkin
Given a session started with `--mode chat`
And the rendered prompt shows `## [Message]` in the plan structure and omits `## Available Actions`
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
- **Prompt recomposition on mode change**: If `--mode` changes an existing session's mode, then the session-root prompt is rewritten through the same recomposition path a persona switch uses, because Option A reuses the stored prompt verbatim and a stale prompt would advertise unavailable actions.
- **Custom prompt carrying `<response_format>`**: If a resolved agent prompt carries its own `<response_format>`, then the shared MRP remains skipped as today, so the bundled template never reaches the model; the validation guard still rejects actions outside the active allow-list.
- **`MESSAGE` in every mode**: If a plan consists only of `## Message`, then it remains valid in every mode, including a freeform mode; `Message` is a communication turn, not an action subject to the allow-list.
- **Parser accepts before validator rejects**: If a model emits a disallowed action type, then the parser still builds the `Plan` and validation emits the actionable allow-list error, rather than parsing rejecting it as malformed syntax.
- **Freeform empty reply**: If the model returns an empty completion in a freeform mode, then the existing empty-response retry path applies, so no empty `## Message` plan is fabricated.
- **Freeform plan envelope**: If no action is allowed, then the model emits the standard plan envelope (H1 title, metadata list, `## Rationale` fence, `## Message` section); the rendered prompt shows `## [Message]` in the Structure block, omits `## Available Actions`, and renders the Lorem Ipsum example with `## Message` in place of `## Action Plan`; no harness wrapper exists, and pre-flight validation rejects any action outside the empty allow-list.
- **Template syntax error**: If the bundled MRP template has invalid Jinja2 syntax, then prompt composition fails as a `TeddyError` naming the template error instead of emitting a broken prompt.
- **Template context contract**: The template reads the active allow-list only through the `actions` set; a condition referencing a missing template variable raises an error wrapped as a `TeddyError` instead of silently hiding content, and action conditions compare against the fixed seven action names.
- **Conditional whitespace collapse**: If a conditional block is hidden, then blank lines inside that block collapse with it, leaving no orphaned headings or doubled blank lines, and every rendered heading keeps a blank line before and after its text for Markdown highlighting.
- **Duplicated action definition**: If an edit leaves two un-gated blocks for the same action, then a rendered prompt contains that action twice; the prototype's render check pins that every action heading renders exactly once per mode.
- **Example covers only allowed actions**: If a mode allows only some of the seven actions, then the `## Example` section renders only the example blocks for the allowed actions; if no action is allowed (a freeform mode), it renders the same Lorem Ipsum example with `## Message` in place of `## Action Plan`.
- **Freeform keeps the plan envelope**: If the allow-list is empty, then the plan envelope and its response rules (`Response Boundaries`, `State Transition Protocol`, `Code Block Formatting`, `Message Protocol`, `Handoff Protocol`, `Validation Failure Recovery`, `Structure`) still render alongside `Language Directives` and `Communication Hygiene`, while action definitions, `## Available Actions`, and action-specific policies drop out.
- **Self-contained instructions**: If an action is absent from the allow-list, then every section that requires it is omitted entirely — `Version Control` needs `EXECUTE`, `Conflict Resolution Protocol` needs `READ`, `EDIT`, and `EXECUTE`, `Programmatic Edits` needs `EDIT` and `EXECUTE`, and each action definition needs its action — instead of rendering a negative fallback; remaining guidance that the model cannot perform directly is worded as an affirmative request to the user, and one Message Protocol ask-user/code-block sentence renders whenever fewer than seven actions are available.
- **Stateless execute path**: If `--plan-content` is used with `--mode`, then the specified mode or `default_mode` applies for that invocation only and the guard still runs before dispatch; no session metadata is written.
- **Legacy persona prompt mentions**: If an agent prompt names an action the active mode excludes, then pre-flight validation rejects that action at runtime, so the harness restriction wins over stale prompt text; the bundled MRP is rendered for the mode, but custom prompt text is not rewritten.
- **Arbitrary custom mode name**: If `.teddy/config.yaml` defines `random-name` under `modes:`, then `--mode random-name` resolves it and every template condition evaluates against its action list, because the template keys on actions rather than mode names.
- **No composition-time mode banner**: Prompt composition never prepends the active mode name or allowed-actions list to MRP text; the filtered action definitions and conditional blocks alone convey the allow-list.

## Key Unknowns

- [ ] [Technical] Freeform reply with arbitrary Markdown headings: The freeform prompt keeps the plan envelope and the model writes the `## Message` body, while the strict plan parser handles heading levels across the document; whether arbitrary `#`/`##` inside the reply survive a round-trip through `MarkdownPlanParser` is unverified. Design Sensitivity: if arbitrary headings survive, the reply is stored verbatim; if not, the Message guidance restricts headings to `###` and deeper (no harness wrapper exists to demote them).
- [ ] [Functional] Prototype template and freeform wording: The prototype fixes the Jinja2 template syntax, the `actions` context set, the block conditions, `trim_blocks`/`lstrip_blocks` whitespace handling, the freeform envelope and Message wording, the affirmative ask-the-user wording, the numbered Communication Hygiene list, and the gated Message Protocol sentence; user review may request different wording. Design Sensitivity: a wording change touches only the template text; a condition change touches only the template expressions; no custom parser exists to change.
- [ ] [Functional] Per-mode prototype review: Before implementation, the Prototyper renders `spikes/action-modes/MRP.md.j2` with the `actions` set of each predefined mode (`execute`, `edit`, `read`, `chat`) from the bundled `config.yaml` and presents the rendered MRP for each mode to the user so layout bugs or minor wording changes surface before code lands. Design Sensitivity: a wording change touches only template text; a condition change touches only template expressions.

## Impact

1. `[NEW]` `ActionMode` domain value object — mode name plus allowed action set; freeform is derived from the empty set; validation against the seven non-`MESSAGE` `ActionType` names.
2. `[EXTEND]` `IConfigService` / `YamlConfigAdapter` — expose validated `modes` and `default_mode` lookups while preserving generic `get_setting`; bundled `resources/config/config.yaml` gains the built-in defaults.
3. `[EXTEND]` `IPromptManager` / `PromptManager` — accept the active mode/allow-list on composition and session resolution; render the bundled `MRP.md.j2` as a Jinja2 template with the active allow-list as the `actions` set (wrapping template errors in `TeddyError`); keep the `<response_format>` skip behavior for the shared MRP itself.
4. `[EXTEND]` `IPlanValidator` / `PlanValidator` — accept the active allow-list and report disallowed actions as structured validation errors; keep existing per-action checks intact.
5. `[EXTEND]` `__main__.py` commands `start`, `resume`, `execute`, `get-prompt` — add `--mode <name>`; `session_cli_handlers.py` command bodies resolve and persist it; `get-prompt` previews the rendered composition.
6. `[MIGRATE]` `ExecutionOrchestrator.execute` and `.resume` — receive the resolved allow-list and pass it into validation; guard every plan execution including `--plan-content`.
7. `[MIGRATE]` `SessionOrchestrator` (`execute`, `resume`, pipeline/message flow), `SessionLifecycleManager` (turn boundary and pending-plan replies), `SessionReplanner` (replan validation), `PlanningService` and `SessionPlanner` (planning) — thread the session mode from metadata to planning, prompt fetch, validation, and next-turn carry-over.
8. `[MIGRATE]` `TextualPlanReviewer` submit/execution and persona-switch recomposition (`textual_plan_reviewer_previews.py`) — validate with the active allow-list and recompose the session-root prompt when mode changes, using the same seam a persona switch uses.
9. `[MIGRATE]` `resources/MRP.md` — convert the bundled MRP to the Jinja2 template at `resources/MRP.md.j2` from the prototype (renaming the resource, updating `_MRP_FILENAME`, and the harness resource-root fixtures; each action section keyed on `"<ACTION>" in actions`, freeform on `not actions`, whitespace settings `trim_blocks`/`lstrip_blocks`) and keep the literal tags untouched; no mode-name branches exist.
10. `[PRUNE]` `spikes/action-modes/` — delete once the production MRP, mode behavior, and tests land, per the project archiving policy.

### Explicitly excluded surfaces

- `teddy context` and context assembly output generation: context payload does not plan or execute actions.
- Pure `## Message` turns: already communication turns with no action validation target beyond their plan shape.
- Session log/report rendering: action log format stays unchanged; a disallowed action never reaches execution.

## Deliverables

- [ ] **Interface** - Introduce the action-mode domain value object and mode resolution contracts: mode name to allowed action set, empty set means freeform, unknown mode/action/default errors under `TeddyError`; extend prompt composition and plan validation interfaces additively with an active-mode/allow-list parameter whose omission preserves `execute` behavior.
- [ ] **Harness** - Extend shared test harness to seed `modes` and `default_mode` in temporary workspace config, drive a chosen mode through CLI/session/stateless paths, assert rendered prompt output and validation outcomes, and exercise a scripted freeform completion through the existing fake LLM; no new global patching.
- [ ] **Wiring** - Add `--mode <mode-name>` to `start`, `resume`, `execute`, and `get-prompt`; resolve precedence and persist session mode; thread the allow-list through start, resume, pending plan, TUI submit, replan, and stateless `--plan-content` paths into validation and prompt composition; implement `get-prompt --mode` preview.
- [ ] **Core** - Implement mode resolution and config validation; enforce the allow-list in pre-flight validation with structured errors; render the bundled `MRP.md.j2` Jinja2 template with the `actions` set (wrapping template syntax errors as `TeddyError`); keep `MESSAGE` always available and leave freeform mode on the standard plan envelope with a `## Message` body section.
- [ ] **Adapter** - Parse and validate `modes`/`default_mode` from `.teddy/config.yaml` (translating YAML problems to `TeddyError`), ship built-in mode defaults in bundled `config.yaml`, persist `mode` through session metadata/next-turn carry-over, and recompose the session-root prompt on a mode switch through the persona-switch seam.
- [ ] **Migration** - Convert bundled `MRP.md` to `resources/MRP.md.j2` as the Jinja2 template from the prototype, migrate every named execution and prompt surface, handle legacy config and session defaults, and update component docs where mode behavior changes their contracts.
- [ ] **Cleanup** - Remove the `spikes/action-modes/` prototype once the production MRP and tests land, delete any compatibility shims added during migration, and mark the slice completed at handoff.

## Implementation Notes

The prototype at [spikes/action-modes/MRP.md.j2](/spikes/action-modes/MRP.md.j2) is the visual reference for the template conditions, whitespace placement, and freeform-mode structure and Message guidance. It is a spike artifact: no module under `src/` or `tests/` may import it. Component doc updates and any deviations from the prototype will be recorded here during implementation.

## Verification

1. **Preview a restricted prompt:**
   Run `uv run teddy get-prompt developer --mode read`.
   Confirm the output contains READ and RESEARCH action definitions, contains no EDIT/EXECUTE/CREATE/MOVE/DELETE definitions, includes the affirmative ask-user sentence for commands and file contents, and omits Version Control, Conflict Resolution Protocol, and Programmatic Edits.
2. **Verify custom mode configuration:**
   Add a `my-mode` entry under `modes:` in `.teddy/config.yaml` with `actions: [READ, RESEARCH]`, then run `uv run teddy get-prompt developer --mode my-mode`.
   Confirm the READ/RESEARCH blocks render and a non-existent mode name or action name fails with a `TeddyError` naming valid choices.
3. **Verify the validation guard:**
   With a plan file containing an EDIT action, run `uv run teddy execute <path-to-plan> --mode read`.
   Confirm the command exits before execution with a validation error naming EDIT and the allowed actions, and no file changes.
4. **Verify chat mode envelope:**
   Run `uv run teddy get-prompt assistant --mode chat` and confirm the output contains the plan structure with `## [Message]`, omits `## Available Actions`, and renders the Lorem Ipsum example with `## Message` in place of `## Action Plan`.
   Then run `uv run teddy start -a assistant -m "Hello in chat mode" --mode chat` with a model that returns the envelope and a `## Message` section; inspect the turn's `plan.md` and `report.md`.
   Confirm `plan.md` is a valid plan with a single `MESSAGE` action, the turn is treated as a communicating turn with no actions executed, and the report reflects the response.
5. **Verify resume mode switch:**
   Start a session with `uv run teddy start -a developer -m "Review the module" --mode read`, then run `uv run teddy resume --mode edit`.
   Confirm session metadata records `mode: edit`, the session-root prompt now contains the edit action set, and a subsequent pending plan is validated against that allow-list.
