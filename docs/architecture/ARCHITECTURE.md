# System Architecture: TeDDy

This document outlines the technical standards, conventions, and setup process for the `TeDDy` project.

## Architectural Standards

- **Version Control:** Default to Trunk-Based Development on main. Commits MUST follow Conventional Commits. `make commit` is LOCAL-ONLY (stage, pre-commit auto-fix pass, commit); the push is deferred to the session Conclusion via `make push`, which rebases, pushes, then reports CI results back, blocking only on failures the push introduced.
- **Run Environment:** All execution commands MUST be prefixed with the project's designated runner ('uv run').
- **Failure Transparency:** Silent error suppression is strictly forbidden. Generic catch-all blocks MUST NOT be used to swallow errors. Every try/catch block MUST either catch a specific error type or ensure generic catches log full context and re-raise. Empty catch blocks are only allowed with an explicit "safe to ignore" comment.
- **Custom Exceptions:** All custom domain and boundary exceptions MUST inherit from `TeddyError` (`src/teddy_executor/core/domain/models/exceptions.py`). Raising bare `Exception`, `ValueError`, or `RuntimeError` for domain-level rejections or boundary translations is strictly forbidden. The CLI and top-level orchestrators catch `TeddyError` to report user-facing failures, allowing unexpected programming defects (`AttributeError`, `IndexError`, contract assertion failures) to fail-fast with complete diagnostic traces.
- **Testing Strategy:** Scope each suite by the boundary it crosses — Unit for isolated core logic, Integration for adapters and stateful fakes, Acceptance for outer-boundary journeys — and mandate designated temporary directories for detritus (`tests/.tmp/`). The Test Harness is a first-class boundary requiring its own unit tests. Mandate: Real domain objects for logic; In-Memory Fakes for state-managing Outbound Ports; Mocks ONLY for un-verifiable external side-effects. To prevent Mock Poisoning, any allowed Mocks MUST strictly bind to their target contracts (e.g., via the project's designated mock registration helper that enforces auto-speccing) to prevent Signature Drift. Direct instantiation of bare, dynamic mock objects is strictly forbidden. Global/runtime module patching is strictly forbidden to prevent State Leakage; swap dependencies explicitly via Constructor Injection. Ensure the suite is designed to be fast and parallelized. A session-scoped, autouse fixture (`_assert_no_test_pollution`) snapshots `git status --porcelain` before the suite and asserts no filesystem pollution after all tests complete, acting as a Poka-Yoke against stray test artifacts.
- **Dependency Injection:** Mandate strict Constructor Injection for all core domain services. All dependencies MUST be passed explicitly via constructors. Defaulting to null or dynamic resolution via a global or passed container is strictly forbidden. Core domain logic MUST NOT import or depend on external Dependency Injection frameworks or containers.
- **Deterministic Boundary & Anti-Pattern Enforcement:** Architectural layer boundaries (Core isolation from outer layers and adapter libraries), `spikes/` isolation, and banned test doubles (`mock.patch`, bare `MagicMock`) MUST be enforced via deterministic linter rules or CI `manual`-stage structural hooks rather than relying solely on prose documentation.
- **Centralized Configuration:** Hardcoded "magic numbers" or scattered fallback values for application logic are strictly forbidden. All configurable parameters MUST be centralized in the project's designated configuration layer (e.g., `IConfigService`). (Documented exception: the interrupt-feedback knobs introduced by Bug 58 — `InterruptGuard.GRACE_WINDOW_SECONDS` and `ShellAdapter._POLL_INTERVAL_SECONDS` — are intentional module-level code constants per an explicit 2026-10-03 product decision, not config-layer settings. The interruptible-wait wake slice `interruptible_call._POLL_SECONDS` follows the same treatment, as do the waiting indicator's `SPINNER_FRAMES` and `SPINNER_REFRESH_PER_SECOND`, which describe presentation frames rather than configurable behaviour. Its `SECONDS_PER_MINUTE` and `SECONDS_PER_HOUR` join them as calendar arithmetic rather than tunable settings, so the elapsed field's unit boundaries cannot drift.)
- **CI Pipeline:** Define two parallel jobs: 1) Blocking OS matrix test suite. 2) Non-blocking (continue-on-error: true) quality checks running fast formatters, linters, security/secret scanners, type checkers, and repository-wide structural checks (excluding sandboxes and third-party dependencies). The blocking test job MUST carry a wall-clock cap. The per-test CI budget MUST come from one shared test-harness constant, because the thread timeout method terminates an xdist worker outright.
- **Pre-commit Hooks:** Local pre-commit MUST stay fast: scoped strictly to staged files and limited to fast auto-fixers (`ruff check --fix`, `ruff format`, whitespace/EOF fixers), `detect-secrets`, and `check-merge-conflict`. The heavier checks — static type-checking (`mypy`), security scanning (`bandit`, `pip-audit`), the automated DI boundary verifier (ensuring core domain logic has zero external DI container imports), the rules to ban bare mock objects, and the repository-wide structural checkers — are scoped to the non-default `manual` stage and run explicitly in CI's non-blocking quality job.
- **Post-commit Execution:** The full test suite runs in a post-commit hook as an unskippable safety net. The hook is defined in `.pre-commit-config.yaml` with `stages: [post-commit]`. The hook script lives at `.githooks/post-commit.py` (cross-platform Python). If tests fail, the commit is automatically reverted via `git reset --soft HEAD~1`, keeping changes staged for investigation. This ensures `--no-verify` cannot bypass the test gate. The hook MUST first skip automated git operations (`rebase-merge`, `rebase-apply`, `MERGE_HEAD`, `CHERRY_PICK_HEAD`) so that `git pull --rebase` cannot silently drop replayed commits.

- **Experimental Code:** The `spikes/` directory is for rapid, isolated experimentation (including `debug/`, `prototypes/`, and `showcases/`) and is explicitly excluded from all quality gates (linting, types, complexity).

---

## Ubiquitous Language

The canonical domain vocabulary for TeDDy. All documentation, component names, tests, and agent prompts must use these terms consistently.

- **Session:** A stateful, multi-turn collaboration sequence between a user and an agent persona, persisted under `.teddy/sessions/<name>/`.
- **Turn:** A single discrete plan-execute cycle inside a session, identified by a zero-padded directory number containing `input.md`, `plan.md`, and `report.md`.
- **Agent Persona:** A specialized system prompt guiding a distinct phase of the software delivery lifecycle (Pathfinder, Architect, Prototyper, Developer, Debugger, Assistant).
- **Plan:** An immutable Markdown artifact (`plan.md`) generated by an agent, containing a structured rationale and either an action plan or a message.
- **Execution Report:** An immutable record (`report.md`) detailing the factual outcome, action logs, and any validation errors of a turn's execution.
- **Context Payload (`input.md`):** The complete forward-looking worldview assembled by `teddy context` for an upcoming turn. Its sections are ordered for provider prefix caching: the byte-stable `## System Information`, the session's own `## Session Resources` and `## Session History`, then the per-turn `## Git Status`, `## Project Structure`, and `## Resource Contents`, closing with the volatile `## Runtime` rows. Every byte ahead of the newest history entry is identical between two consecutive payloads.
- **Session Context (`session.context`):** The persistent set of file paths included across every turn in a session, seeded initially from `init.context`.
- **Turn Context (`turn.context`):** The dynamic working set of file paths scoped strictly to the current turn, updated forward-looking by `READ` actions.
- **Session Root:** The directory of the session a context payload is assembled for (`.teddy/sessions/<name>/`). Every `get_context` caller running inside a session supplies it, and it gates the session-mode payload shape: a session-scoped path that is the session's own history renders under `## Session History`, a session-scoped path that is not renders under `## Session Resources`, and every turn-scoped path renders under `## Resource Contents`. A file read from another session is a resource, not our own history. `None` means no session is in scope: the hoist is skipped, neither session section renders, and every resource renders under `## Resource Contents`.
- **Session Name:** The folder fragment a session carries after its `YYYYmmdd_HHMMSS-` timestamp prefix. A name typed on the command line is kept verbatim — capitals, spaces and digits included — and only a message-derived name is produced by `slugify`, so `Auth 2.0 Rewrite` and `fix-bug-42-parser` are both valid names. `create_session` rejects any name that is not exactly one portable path segment with `InvalidSessionNameError` and never re-slugifies it, because a second slugification is what once mangled typed names.
- **Session Slug:** The timestamp-stripped folder name a resume matches against, compared casefolded with the latest match winning. It is a lookup key, not a transformation: the stored folder keeps its original capitals and spaces, so `teddy resume "Auth 2.0 Rewrite"` matches `20261130_120000-Auth 2.0 Rewrite`, and shell quoting is the caller's concern.
- **Action:** A single atomic operation within a plan (`CREATE`, `EDIT`, `EXECUTE`, `READ`, `RESEARCH`, `MOVE`, `DELETE`).
- **Execution Sequence:** The `int` an action records when the orchestrator loop or the reviewer resolves it — dispatched or skipped, never at parse. It is the one ordering key behind both the console log and `report.md`, and a hand-executed action keeps the number it recorded, so a partly hand-executed plan reports the order its actions actually ran.
- **Communicating Turn:** A turn that outputs a `## Message` instead of an `## Action Plan`, used for approval gates, user questions, or handoffs.
- **Plan Approval (`require_approval`):** Whether the plan is reviewed before its actions run. Derived from `--yolo`, `yolo_default`, and `--pipeline`, resolved once at startup and threaded down as the `require_approval` flag. When set, the TUI plan reviewer presents the whole plan for one batch review; actions are selected, edited, or deselected there, and no per-action prompt follows. The flag once carried the name `interactive`, which read like presence while meaning approval. It answers "may this run act without asking?", never "is someone there to answer?".
- **User Presence:** Whether a human can answer a prompt right now. Derived from `ISystemEnvironment.isatty()` (a terminal is attached to stdin) and `--pipeline` (a pipeline run never prompts). It answers "is someone there to answer?", never "may this run act without asking?".
- **Prompt:** A request for user input inside a run — the startup setup questions, the blank `-m` prompt on resume, the awaiting-reply reply. Every prompt MUST gate on User Presence, never on Plan Approval, because the two signals are independent: a yolo run at a terminal has presence and no approval, a pipeline run has neither. Gating a prompt on approval is why `teddy resume -m ""` once resumed with no prompt under `yolo_default: true`.
- **Candidate:** A window of consecutive file lines seeded by the matcher's heuristic tiers and scored against a FIND block; the ambiguity count is the number of refined candidates at or above the similarity threshold.
- **Token Usage:** The provider's own per-completion accounting for a turn — its input `prompt_tokens` and the portion it served from its prompt cache (`cached_tokens`) — persisted as integers in `meta.yaml` beside the running `cumulative_*` pair the Session Cost line derives its cache ratio from. Distinct from `token_count`, the client's pre-call request estimate that drives the context-budget check.
- **Web Content Cache:** The session-scoped, URL-keyed store of remote fetch outcomes at `<session_root>/.web_cache.json`, holding one record per URL: the untruncated body of a successful fetch, or the single-line reason a failed one could not be fetched. An absent entry means "not fetched yet", never "fetch failed", and a recorded failure keeps its reason reachable for the rest of the session.
- **Web Content Service:** The core coordinator every remote fetch passes through. It consults the cache, fetches on a miss, stores the verbatim outcome, and caps only the value a caller asked to have capped.
- **Auto-Pruning:** The ordered heuristics that deselect session-context items so the turn context stays bounded: validation-failure pruning, then the retention ceiling, then the global Turn-scope budget. `auto_pruning.enabled: false` disables the chain and returns the context unchanged.
- **Retention Ceiling:** `auto_pruning.max_turns_retention` bounds how many distinct turns the turn-scoped context may hold. Nothing is deselected at or below it; past it, only the newest `max(1, max_turns_retention - retention_batch + 1)` turns survive, never fewer than one, and `auto_pruning.retention_batch` is how many of the oldest turns drop together, so a batch of `1` reproduces the per-turn cadence.
- **Waiting Indicator:** The transient spinner line `IUserInteractor.begin_waiting` / `end_waiting` bracket around a model call: one line beneath the telemetry carrying a parenthesised elapsed prefix (`(3s)`, growing to `1m0s` and `1h3m29s`), erased on completion, and rendered only when a terminal is attached so redirected logs and CI transcripts stay newline-delimited. It draws on the terminal behind the turn-wide `Tee` mirror rather than on the mirror itself, so its animation frames stay out of `history.log` while the durable banner, telemetry, and retry notices keep reaching it, and it claims its open region atomically because the thread that receives a quit and the worker's own `finally` can both reach teardown.
- **Session Cost:** The one recorded-money answer for a session. `resolve_session_cost` decides it from the turn's own `meta.yaml` — the recorded-cost signal or a priced model, never `cumulative_cost > 0` — and `format_cost_usd` renders it on every surface at exactly four decimals, with `$???` for an unrecorded figure, so the panel, the terminal telemetry line, and the guardrail notice cannot disagree. A recorded free-provider `0.0` and an unmeasured `None` are different facts and never render alike. `format_cached_share` derives the ` (NN% cached)` suffix from the turn's cumulative prompt/cached pair, so the terminal line and the reviewer's Session Cost row state one percentage under one guard, and an unrecorded cost or an absent cache renders no suffix at all.
- **Model Identity:** The `(name, provider)` pair the reviewer displays. `ProjectContext.model_name` carries the effective model the composition root resolved, and `split_model_identity` derives the provider from its leading `/` segment because a LiteLLM provider prefix is optional, so a provider-less model reports `unknown` and an unresolved one `Unknown`.

---

## Component Map

This section serves as both the strategic **Boundary Map** and the detailed **Component Map** for the system.

**Boundary Analysis:** The `teddy_executor` follows a Hexagonal Architecture. The boundary separates the core business logic (domain models, services, and ports) from the platform-specific integration layer (the CLI) and infrastructure (the local filesystem, shell, and web). **Primary Adapters** act as the explicit translation layer across this boundary, ensuring the core remains isolated and independently testable.

### Core

- **[ExecutionReport](./core/domain/execution_report.md):** A strongly-typed, immutable data structure representing the outcome of a plan execution.
- **[ShellOutput](./core/domain/shell_output.md):** A strictly-typed DTO representing the result of a shell command execution.
- **[WebSearchResults](./core/domain/web_search_results.md):** A strictly-typed DTO representing the aggregated results from a web search.
- **[ProjectContext](./core/domain/project_context.md):** A strictly-typed DTO representing the aggregated project context for display.
- **[ActionPorts](./core/domain/action_ports.md):** A DTO grouping the outbound ports required by the ActionFactory to maintain low constructor complexity.
- **[Plan](./core/domain/plan.md):** The parsed plan and its actions: `Plan` owns the sequence rule (`next_execution_sequence()`), and `ActionData` records `execution_sequence` when an action is resolved rather than at parse.
- **[TokenUsage](./core/domain/token_usage.md):** A frozen value object carrying the provider's `prompt_tokens` and `cached_tokens` for one completion.
- **[CachedWebContent](./core/domain/cached_web_content.md):** The typed outcome of one remote fetch: exactly one of an untruncated body or a single-line failure reason, so a cached failure can never be read as fetched content.
- **[ConfigSchema](./core/domain/config_schema.md):** The typed configuration view: canonical defaults, type coercion, the `agents` overlay extractor, and the effective-model resolver.
- **[Domain Exceptions](./core/domain/exceptions.md):** The exception vocabulary raised across the boundary: `TeddyError` as the declared root plus the concrete failures that carry a caller-actionable payload.
- **[InterruptGuard](./core/utils/interrupt_guard.md):** A core utility owning the process SIGINT disposition and the two-phase drain-then-escalate policy, with `install()`/`restore()` claim ownership and the recorded press source.
- **[Tee](./core/utils/io.md):** A stream-duplicating context manager and writer proxy that mirror `sys.stdout` and `sys.stderr` into the session `history.log` instead of adding new log statements.
- **[MessageRenderer](./core/utils/message_renderer.md):** Renders a Message body to a terminal console: unbounded-width Markdown prose so the terminal owns the fold, verbatim delimiter lines per fenced block, and inline code without the default background fill.
- **[Shared Path Utilities](./core/utils/paths.md):** A stateless module of pure path helpers single-sourcing resource-path normalization, the pre-authored-Markdown-over-stale-sibling preference, and `match_prompt_stem`, the casefolded-stem lookup that resolves one agent's prompt file without a guessed filename.
- **[Shared String Utilities](./core/utils/string.md):** A stateless module of pure string helpers single-sourcing agent-name canonicalisation, message-to-slug derivation, action-aware output truncation, and `Lines`-range extraction.
- **[ActionDispatcher](./core/services/action_dispatcher.md):** A service that resolves and executes a single action, delegating to the `ActionFactory`.
- **[ActionFactory](./core/services/action_factory.md):** A factory service that creates validated `Action` domain objects from raw plan data.
- **[WebContentService](./core/services/web_content_service.md):** The coordinator owning the single cached-fetch workflow behind context assembly, a READ on a URL, and the reviewer's URL preview.
- **[EditMatcher](./core/services/edit_matcher.md):** Heuristic block matcher that scores candidate windows and decides EDIT ambiguity.
- **[EditSimulator](./core/services/edit_simulator.md):** A pure service for applying a sequence of FIND/REPLACE edits to a string in memory.
- **[ContextService](./core/services/context_service.md):** The service that implements `IGetContextUseCase` by orchestrating outbound ports to gather and format project context.
- **[ExecutionOrchestrator](./core/services/execution_orchestrator.md):** The primary service that implements `IRunPlanUseCase`, managing the step-by-step execution of a parsed `Plan` object.
- **[InitService](./core/services/init_service.md):** The service that implements `IInitUseCase`, ensuring projects are initialized before command execution. Supports a configurable template directory.
- **[PlanningService](./core/services/planning_service.md):** Orchestrates context gathering and LLM interaction to generate plans.
- **[SessionService](./core/services/session_service.md):** Implements `ISessionManager` to manage the filesystem structure and metadata for TeDDy sessions.
- **[PromptManager](./core/services/prompt_manager.md):** Resolves agent prompts and turn metadata for the session audit trail.
- **[SessionLoopGuard](./core/services/session_loop_guard.md):** Implements `ISessionLoopGuard`, resolving the turn and cost limits and returning a halt verdict with its reason.
- **[SessionLifecycleManager](./core/services/session_lifecycle_manager.md):** Owns the session turn boundary: the resume state machine, replan coordination, the one `report.md` writer, and the transition into the next turn.
- **[SessionOrchestrator](./core/services/session_orchestrator.md):** A wrapper service implementing the "Turn Transition Algorithm" and "Auto-Naming" logic.
- **[SessionPlanner](./core/services/session_planner.md):** Handles interactive turn planning and dynamic session renaming.
- **[SessionPruningService](./core/services/session_pruning_service.md):** Applies the auto-pruning heuristics (validation-failure pruning, the retention ceiling, the Turn-scope budget) to session context.
- **[MarkdownPlanParser](./core/services/markdown_plan_parser.md):** A service that parses a Markdown plan string into a `Plan` domain object using a strict, single-pass AST traversal.
- **[Action Parser Strategies](./core/services/action_parser_strategies.md):** A set of strategy functions for parsing specific action types within a plan.
- **[Parser Metadata](./core/services/parser_metadata.md):** Specialized logic for extracting parameters from metadata lists and messages during plan parsing.
- **[Parser Infrastructure](./core/services/parser_infrastructure.md):** Low-level utilities for AST traversal, stream management, and path normalization used during plan parsing.
- **[MarkdownReportFormatter](./core/services/markdown_report_formatter.md):** Implements `IMarkdownReportFormatter` using the Jinja2 template engine to generate CLI reports.
- **[PlanValidator](./core/services/plan_validator.md):** Implements `IPlanValidator` using a strategy pattern to run pre-flight checks on a plan's actions.
- **[Money](./core/utils/money.md):** The one money standard: `format_cost_usd` renders any recorded amount at four decimals and an unrecorded one as `$???`, `resolve_session_cost` decides whether a turn's accumulated cost is a recorded figure, and `format_cached_share` renders the provider cache share as ` (NN% cached)` from the cumulative token pair.
- **[Model Identity](./core/utils/model_identity.md):** Splits a LiteLLM model string into the `(name, provider)` pair the reviewer's Context panel states, deriving the provider from the optional leading prefix.

- **[SessionNotices](./core/utils/session_notices.md):** Single-sources the resume hint and the interrupt, prompt, and termination composition every session ending renders, so one vocabulary reaches every boundary.
### Ports

#### Inbound (Driving)

- **[IGetContextUseCase](./core/ports/inbound/get_context_use_case.md):** Orchestrating the collection of project context.
- **[IInitUseCase](./core/ports/inbound/init.md):** Project auto-initialization.
- **[IRunPlanUseCase](./core/ports/inbound/run_plan_use_case.md):** Executing a plan from a raw Markdown string.
- **[IPlanningUseCase](./core/ports/inbound/planning_use_case.md):** Generating a plan from a user message.
- **[IPlanReviewer](./core/ports/inbound/plan_reviewer.md):** Interactive review and modification of a plan.
- **[IPlanParser](./core/ports/inbound/plan_parser.md):** Parsing a plan from a raw string into a `Plan` object.
- **[IPlanValidator](./core/ports/inbound/plan_validator.md):** Performing pre-flight validation of a `Plan` object.

#### Outbound (Driven)

- **[IAgentCatalog](./core/ports/outbound/agent_catalog.md):** Discovering which agent personas the workspace declares.
- **[IConfigService](./core/ports/outbound/config_service.md):** Retrieving application configuration and secrets.
- **[IExecutionReportAssembler](./core/ports/outbound/execution_report_assembler.md):** Assembling an `ExecutionReport` from execution outcome data.
- **[IEnvironmentInspector](./core/ports/outbound/environment_inspector.md):** Gathering information about the host operating environment.
- **[IFileSystemManager](./core/ports/outbound/file_system_manager.md):** Technology-agnostic file system operations (`create`, `read`, `edit`, `move`, `delete`).
- **[ILlmClient](./core/ports/outbound/llm_client.md):** Communicating with a Large Language Model.
- **[IMarkdownReportFormatter](./core/ports/outbound/markdown_report_formatter.md):** Formatting an `ExecutionReport` into a Markdown string.
- **[IPdfExtractor](./core/ports/outbound/pdf_extractor.md):** Turning raw PDF bytes into extracted text.
- **[IQuitKeyListener](./core/ports/outbound/quit_key_listener.md):** Terminal single-key quit listener: an idempotent, TTY-gated start/stop lifecycle plus the injected trigger hook.
- **[IRepoTreeGenerator](./core/ports/outbound/repo_tree_generator.md):** Generating a file tree, respecting `.gitignore` and `.teddyignore` files.
- **[ISessionLoopGuard](./core/ports/outbound/session_loop_guard.md):** Guardrails that bound unattended session runs.
- **[IShellExecutor](./core/ports/outbound/shell_executor.md):** Executing shell commands and returning a `ShellOutput` DTO.
- **[IUserInteractor](./core/ports/outbound/user_interactor.md):** Prompting the user for confirmation and free-text input.
- **[IWebContentCache](./core/ports/outbound/web_content_cache.md):** Session-scoped store of fetched remote content, keyed by URL and holding untruncated bodies only.
- **[IWebScraper](./core/ports/outbound/web_scraper.md):** Fetching and converting remote web page content to Markdown.
- **[IWebSearcher](./core/ports/outbound/web_searcher.md):** Performing web searches and returning structured results.
- **[ISessionManager](./core/ports/outbound/session_manager.md):** Managing turn directories and metadata persistence.

### Adapters

#### Inbound (Driving)

- **[CLI Adapter](./adapters/inbound/cli.md):** The primary inbound adapter that drives the application via the `Typer` CLI framework.
- **[Session CLI Handlers](./adapters/inbound/session_cli_handlers.md):** The `start`, `context`, and `resume` command bodies, the startup preamble shared by both session entry points, and the detection helpers that tell a command whether it runs inside a session.
- **[TextualPlanReviewer](./adapters/inbound/textual_plan_reviewer.md):** Implements `IPlanReviewer` using a dual-pane `Textual` TUI (ActionTree/ParameterDetail) for interactive plan review.
- **[Interrupt Scope](./adapters/inbound/interrupt_scope.md):** The shared context-manager seam that owns the SIGINT disposition and the quit-key listener lifecycle for both interruptible boundaries.

#### Outbound (Driven)

- **[ConsoleInteractor](./adapters/outbound/console_interactor.md):** Implements `IUserInteractor` for the console, providing diff previews for file operations.
- **[ConsoleTooling](./adapters/outbound/console_tooling.md):** A utility for centralized discovery of editors and diff viewers, respecting configuration and system environment.
- **[WaitingIndicator](./adapters/outbound/console_waiting_indicator.md):** Owns the single transient stderr live region drawn while a model generates a plan, implementing `IWaitingIndicator`.
- **[LiteLLMAdapter](./adapters/outbound/litellm_adapter.md):** Implements `ILlmClient` using the `litellm` library for multi-provider LLM communication.
- **[LocalAgentCatalog](./adapters/outbound/local_agent_catalog.md):** Implements `IAgentCatalog` by delegating discovery to `list_prompt_names()` over `.teddy/prompts/`.
- **[LocalFileSystemAdapter](./adapters/outbound/local_file_system_adapter.md):** Implements `IFileSystemManager` for the local disk using Python's `pathlib`.
- **[LocalRepoTreeGenerator](./adapters/outbound/local_repo_tree_generator.md):** Implements `IRepoTreeGenerator` using the `pathspec` library to handle ignore files.
- **[OpenRouterMetadataHydrator](./adapters/outbound/openrouter_hydrator.md):** Implements the internal `IOpenRouterHydrator` port, caching OpenRouter catalog metadata.
- **[PypdfExtractor](./adapters/outbound/pypdf_extractor.md):** Implements `IPdfExtractor` using `pypdf`, translating every parse outcome into `PdfExtractionError`.
- **[ShellAdapter](./adapters/outbound/shell_adapter.md):** Implements `IShellExecutor` using Python's `subprocess` module.
- **[SystemEnvironmentInspector](./adapters/outbound/system_environment_inspector.md):** Implements `IEnvironmentInspector` using Python's `os`, `platform`, and `sys` modules.
- **[WebContentCacheAdapter](./adapters/outbound/web_content_cache_adapter.md):** Implements `IWebContentCache` on the local filesystem with an atomic write and a locked merge.
- **[WebScraperAdapter](./adapters/outbound/web_scraper_adapter.md):** Implements `IWebScraper` using `trafilatura` for content extraction and a direct-fetch for GitHub URLs.
- **[WebSearcherAdapter](./adapters/outbound/web_searcher_adapter.md):** Implements `IWebSearcher` using the `ddgs` library for DuckDuckGo searches with automated follow-up scraping.
- **[YamlConfigAdapter](./adapters/outbound/yaml_config_adapter.md):** Implements `IConfigService` by reading configuration from a `.teddy/config.yaml` file.

### Test Harness

- **[MarkdownPlanBuilder](./tests/drivers/plan_builder.md):** A fluent DSL driver for constructing validated Markdown plans. MUST be used in tests to generate plan strings instead of hardcoding raw Markdown.
- **[ReportParser](./tests/observers/report_parser.md):** An "Inverse Adapter" observer that parses Markdown reports back into structured DTOs for assertions.
- **[StylesheetParser](./tests/observers/stylesheet_parser.md):** An "Inverse Adapter" observer that parses a Textual stylesheet into `{selector: {property: value}}`, so a panel gutter is asserted per selector instead of as one opaque string.
- **[DetailPaneReader](./tests/observers/detail_pane_reader.md):** An "Inverse Adapter" observer that reads a populated parameter pane back into a `{key: val}` map in render order, so a reviewer test states one named row instead of re-deriving the traversal.
- **[CliTestAdapter](./tests/drivers/cli_adapter.md):** A specialized driver that drives the CLI in-process and orchestrates builders and parsers.
- **[TestEnvironment](./tests/setup/test_environment.md):** A setup harness that encapsulates DI isolation, environment patching, and workspace management.
- **[TestComposition](./tests/setup/composition.md):** A setup module of reusable pytest fixtures and globally mocked heavy dependencies (e.g., LiteLLM).
- **[EditScenarios](./tests/setup/edit_scenarios.md):** A data-only setup module of canonical EDIT scenarios: composable builders and named content/FIND bundles shared by matcher and validator tests.
- **[ContextScenarios](./tests/setup/context_scenarios.md):** A data-only setup module of canonical context-payload scenarios: three paths driving the session-resources partition branches, a deterministic body per path, and a builder that always emits both session-mode scope keys.
- **[PruningScenarios](./tests/setup/pruning_scenarios.md):** A data-only setup module of canonical retention-boundary scenarios: zero-padded turn paths, explicit sparse-id contexts, and a sequential builder so batch boundaries are observable without a real session.
- **[ContainerStub](./tests/setup/container_stub.md):** A punq-compatible setup stub that resolves mapped types, falls back to a bare `Mock()`, and records each `resolve` call's constructor kwargs so an injected seed stays observable.
- **[FakeAgentCatalog](./tests/setup/fake_agent_catalog.md):** An in-memory `IAgentCatalog` double: a configurable roster canonicalised and de-duplicated like the adapter, a scriptable `AgentCatalogError`, and a `list_calls` record, so a reviewer test drives a populated, empty, or failing roster without touching `.teddy/prompts/`.
- **[TuiDriver](./tests/drivers/tui_driver.md):** Mounts the real `ReviewerApp` for a test, exposes an observation surface over the action tree, and yields a pilot whose tree holds focus.
- **[ReviewerContextScenarios](./tests/setup/reviewer_context_scenarios.md):** A data-only setup module of canonical context-panel shapes (every group, no History, no panel) plus the `### Summary` plan the navigation scenarios drive.
- **[RationaleScenarios](./tests/setup/rationale_scenarios.md):** A data-only setup module of canonical rationale scenarios: fragment builders plus preamble, protocol, non-protocol, fenced-heading, non-splitting, empty-section, duplicate-title, and trailing-whitespace variants, so every splitter branch is drivable from one helper.
- **[SigintDelivery](./tests/setup/sigint_delivery.md):** A setup seam that records simulated SIGINT presses and, in routing mode, invokes the handler installed at press time so an acceptance run drives the real interrupt lifecycle.
- **[FakeClock](./tests/setup/fake_clock.md):** The one scripted monotonic clock: a bare zero-argument callable a test advances by hand, so the interrupt guard's grace window and the completion retry window are driven through every branch without sleeping.

---

## Key Architectural Decisions

This section serves as the "System Law" (Poka-Yoke) for TeDDy. It defines the prescriptive standards that all development work MUST follow.

- **Test Harness:** Reside exclusively in `tests/`. (Ensures strict isolation between production and test code.)
- **Temp Files:** Use `tempfile.mkdtemp()` (system temp directory) for test workspace directories. (Prevents filesystem pollution and avoids space-in-path failures when the project directory contains spaces.)
- **Global Config:** Unify in `tests/conftest.py` exporting from `tests/harness/setup/composition.py`. (Maintains a clean Primary Driving Adapter layer.)
- **Architecture:** Use Hexagonal Architecture (Ports & Adapters). (Enables independent testing and technology swapping.)
- **DI Implementation:** Use the `punq` library. (Decouples services from concrete implementations.)
- **DI Testing:** All tests requiring DI MUST use the centralized `container` fixture. (Ensures isolation and correct patching.)
- **DI Scopes:** Use `punq.Scope.transient` for services and adapters. (Prevents state leakage across CLI turns or tests.)
- **Acceptance Testing:** Use `typer.testing.CliRunner` for in-process execution. (Ensures speed, reliability, and mock respect.)
- **Terminal & Environmental Gates:** `typer.testing.CliRunner` captures stdout and stderr via non-TTY streams, so `isatty()` and `Console.is_terminal` default to `False` in acceptance tests. Any adapter or service gating behavior on terminal state or ambient environment MUST accept an explicit injected capability (such as `Console(force_terminal=...)` or `ISystemEnvironment`) at the composition root, and tests MUST exercise both terminal (`force_terminal=True` or a PTY) and non-terminal (`force_terminal=False`) branches rather than relying on `CliRunner` defaults. (Prevents TTY-gated branches from becoming unobservable in the test suite.)
- **Type Enforcement:** Rely on static checking (Mypy) in CI's non-blocking quality job; do not enforce at runtime. (Balances safety with low overhead.)
- **Structured Output:** Parse output into data structures before assertion. (Ensures resilience to minor formatting changes.)
- **CLI I/O:** Use positional arguments for files; reserve `stdin` for prompts. (Prevents input stream conflicts.)
- **Execution Testing:** Use `--plan-content` with `MarkdownPlanBuilder`. (Maintains protocol validity and test readability.)
- **Cross-Platform Path Assertions:** All tests performing path-based assertions MUST use the `POSIXPathMock.find_call_by_path(method, path)` helper. Manual inspection of `call_args_list` with `str()` comparisons is strictly forbidden as it breaks on Windows due to slash mismatches. Likewise, any mocked method's `side_effect` that matches on a path argument MUST compare through the shared `mocking.to_posix_path(value)` normalizer (e.g. `lambda name: resolved if to_posix_path(name) == to_posix_path(resolved) else None`); a raw `==` against an `os.path.expanduser`-derived baseline silently fails only on Windows because `POSIXPathMock` normalizes the argument BEFORE the side_effect runs. (Ensures CI stability across OS matrix.)
- **Execute Action:** Allow shell chaining and inline directives. (Simplifies protocol and maintains statelessness.)
- **Windows Failure:** Use `cmd /c` to isolate terminating commands. (Ensures parent process can report failures.)
- **Reporting:** Use Jinja2 Macros for modularity. (Ensures consistency and facilitates section extraction.)
- **Money Rendering:** Every displayed monetary amount MUST route through `format_cost_usd`, which renders the recorded amount at exactly four decimal places and an unrecorded amount as `$???`. Four decimals is the one standard on every surface: it is the precision the terminal Session Cost line already renders, it keeps the digits that distinguish two runs, and it absorbs float-accumulation noise (`1.2000000000000002`) below display precision, so the ledger stays the plain float total `meta.yaml` already stores instead of acquiring a second decimal representation. (Prevents the terminal telemetry line, the guardrail limit notice, and the reviewer's Context row from disagreeing about the same session cost.) Enforced deterministically by the `check-money-rendering` structural hook (`.githooks/check_money_rendering.py`, `manual` stage, run as its own step by CI's quality job), which fails on a hand-written dollar float format outside `money.py`; a second renderer is therefore a red build, not a review comment.
- **Reviewer Formatting:** The reviewer's tree and its two right-pane views share one gutter and one separator vocabulary, and both drift modes are a one-line slip no review catches twice. Three rules therefore hold. A `format_*_label` return MUST carry no leading spaces of its own, because the tree guide already owns the left gutter and a literal prefix stacks on it at equal depth, so two rows at the same depth render at two columns. A child widget MUST declare no non-zero `padding`, because CSS padding stacks and the two pane containers own the only inset, with `#rationale-content { padding: 0; }` as the single legal reset that cancels the two cells Textual's `Markdown` widget ships where the inset cannot reach. And an action row states its type and its summary separated by an en dash in all three states — running, executed, and pending — so the whole tree reads in one shape instead of the colon one branch carried. Enforced deterministically by the `check-reviewer-formatting` structural hook (`.githooks/check_reviewer_formatting.py`, `manual` stage, run as its own step by CI's quality job), which AST-parses every `format_*_label` return so a literal split across lines is still caught. Its reach is stated rather than assumed: the label clause matches functions named `format_*_label` only, so a formatter renamed `_render_turn_row` passes unreported, while the CSS clause is unambiguous per selector and zero resets stay legal everywhere.
- **Tolerated-Failure Tracebacks:** The core layer owns the tolerance decision: it catches an expected failure, reports it, and maps it to a degraded value. Because the process root handler renders records as a bare `%(message)s` at `INFO`, attaching `exc_info` there prints a full stack trace for a failure the run continues past, which reads like a crash. Inside `src/teddy_executor/core/`, a record at `WARNING` or below MUST therefore carry the failure reason in its message and MUST NOT attach `exc_info`; a genuine defect signal stays legal (`logger.exception(...)`, an `ERROR`-level record with a trace, and any error that is re-raised, per Failure Transparency). Enforced deterministically by the `check-core-tolerated-tracebacks` structural hook (`.githooks/check_core_tolerated_tracebacks.py`, `manual` stage, run as its own step by CI's quality job), which AST-parses each core module so a call split across lines is still caught; a tolerated-failure traceback in the core is therefore a red build, not a review comment.
- **Canonical Action Narration:** `ActionDispatcher.dispatch_and_execute` is the single narrator of a dispatched action: it logs `{TYPE} - {description}` and then the bare uppercase status on its own line. A second shape for the same event — a bracketed prefix such as `[SKIPPED] EXECUTE: reason` — is how one skip came to narrate differently depending on why it happened, so the skip funnel renders that same pair and the reason lives only in `ActionLog.details`. Enforced deterministically by the `check-bracketed-status-prefix` structural hook (`.githooks/check_bracketed_status_prefix.py`, `manual` stage, run as its own step by CI's quality job), which AST-parses every non-docstring string constant under `src/teddy_executor/` so a literal split across lines is still caught while a docstring naming the retired shape stays legal; a reintroduced bracketed status is therefore a red build, not a review comment.
- **Interrupt Vocabulary:** An interrupted run has exactly one vocabulary and one interaction. `RunStatus.INTERRUPTED` is the only interrupt status — there is no `ABORTED` arm, because a reviewer quit and a SIGINT drain describe the same event — a skip narrates in the canonical pair, the pressed key rides `report.metadata["interrupt_source"]` so both boundaries name the key the operator actually pressed, and an interrupt that ends the session persists `report.md` through `SessionLifecycleManager.persist_report` before returning, never `finalize_turn`, which would fabricate a successor turn for a session that is ending. The question is asked exactly once per interrupt, and the discriminator is the presence of an `ActionStatus.INTERRUPTED` log — a child the shell adapter actually killed — because such a run already leaves the session loop holding the guard that asks for that same press.
- **Encoding:** Explicitly specify `utf-8` for all file operations. (Ensures predictable platform-agnostic behavior.)
- **Serialization:** Enforce strict primitive validation before serialization. (Prevents infinite recursion or hangs from dynamic objects.)
- **Prompt Files Are Plaintext:** Agent prompt files (`src/teddy_executor/resources/config/prompts/*.md`) and the shared protocol base prompt (`src/teddy_executor/resources/MRP.md`) are LLM-facing plain text, NOT machine-parsed XML. They are assembled verbatim into the system prompt. (Rationale: no XML parser ever consumes these files, so XML-reserved characters MUST be written literally — e.g. `<type>` not `&lt;type&gt;`. Escaping adds noise, risks double-escaping, and obscures the text the model actually reads.)
- **DI Boundaries:** The `src/.../core/` directory MUST NOT import or depend on DI frameworks (e.g., `punq`). (Ensures Hexagonal isolation and prevents Service Locator anti-patterns.)
- **Constructor Injection:** All core services MUST use explicit constructor injection. (Mandates transparency and simplifies testing.)
- **Initialization:** Import heavy libraries (`litellm`, `trafilatura`) lazily. (Ensures CLI initializes under 500ms.)
- **Binary Stability:** Abstract heavy binary libs into private getters and mock the getter. (Prevents worker crashes in distributed tests.)
- **Performance:** Optimize core logic and plan validation for performance on large inputs to ensure low-latency feedback loops.
- **Pre-commit Workflow:** Scope local checks strictly to staged files. (Ensures fast feedback loops while delegating global checks to CI.)
- **Transient Resilience:** Outbound adapters for unreliable remote services (LLM, Web) MUST implement stateful retry logic (default 3 attempts) for known transient failure modes (SSL, Timeout, 5xx).
- **Web Content Cache:** Every remote fetch resolves through `WebContentService`, which owns the single cached-fetch workflow behind context assembly, a READ on a URL, and the reviewer's URL preview. It reads and merges the session-scoped `IWebContentCache` (`<session_root>/.web_cache.json`), a URL → `CachedWebContent` record map whose every entry states either the untruncated body or the single-line reason the fetch failed. Every outcome is stored, so a dead URL costs one network attempt per session: its reason reaches the payload as `--- FETCH FAILED: <reason> ---`, and a later READ raises `WebContentFetchError` carrying that reason instead of retrying. A merge re-reads the on-disk map under one process-wide lock and replaces the file atomically, so concurrent fetches cannot drop each other's entry; a missing, corrupt, or malformed file reads as empty, and a bare string value written before records existed still reads as a body. A `None` session root disables caching without creating a file. No TTL is applied; caching is intra-session only.


---

## Debug Diagnostics

- **Activation:** Use scoped environment toggles (e.g., `APP_DEBUG=auth,parser`).
- **Zero-Cost Guards:** All debug and prototype logic MUST use language-native dead-code elimination (e.g., `if __debug__:`) to ensure zero performance impact in production.
- **Branch by Abstraction:** All behavioral alternatives MUST be injected at the Composition Root via Constructor Injection. Mid-logic environment checks are strictly forbidden.
- **State Dumps:** Diagnostics should write transient state to `.tmp/debug/`.
