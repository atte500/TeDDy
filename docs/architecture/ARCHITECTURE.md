# System Architecture: TeDDy

This document outlines the technical standards, conventions, and setup process for the `TeDDy` project.

## Architectural Standards

- **Version Control:** Default to Trunk-Based Development on main. Commits MUST follow Conventional Commits. `make commit` is LOCAL-ONLY (stage, pre-commit auto-fix pass, commit); the push is deferred to the session Conclusion via `make push`, which rebases, pushes, then reports CI results back, blocking only on failures the push introduced.
- **Run Environment:** All execution commands MUST be prefixed with the project's designated runner ('uv run').
- **Failure Transparency:** Silent error suppression is strictly forbidden. Generic catch-all blocks MUST NOT be used to swallow errors. Every try/catch block MUST either catch a specific error type or ensure generic catches log full context and re-raise. Empty catch blocks are only allowed with an explicit "safe to ignore" comment.
- **Custom Exceptions:** All custom domain and boundary exceptions MUST inherit from `TeddyError` (`src/teddy_executor/core/domain/models/exceptions.py`). Raising bare `Exception`, `ValueError`, or `RuntimeError` for domain-level rejections or boundary translations is strictly forbidden. The CLI and top-level orchestrators catch `TeddyError` to report user-facing failures, allowing unexpected programming defects (`AttributeError`, `IndexError`, contract assertion failures) to fail-fast with complete diagnostic traces.
- **Hexagonal Architecture & DI:** Separate core domain/services from adapters via Ports & Adapters, wired at the composition root with `punq` using `punq.Scope.transient` for services and adapters. Core modules MUST NOT import `punq` or depend on outer layers. Adapters isolate framework, UI, OS, and transport state; keep business and workflow orchestration in `core/`.
- **Testing Strategy:** Scope suites by boundary (`tests/suites/unit/`, `tests/suites/integration/`, `tests/suites/acceptance/`), keep workspaces isolated under `tempfile.mkdtemp()` / `tests/.tmp/`, drive the CLI in-process with `typer.testing.CliRunner` and `--plan-content` via `MarkdownPlanBuilder`, and verify output via structured parsers. Use real domain objects, in-memory fakes for stateful ports, and spec-bound mocks (`register_mock` / `autospec=True`) only for un-fakeable external side effects; global `mock.patch` and bare mocks are forbidden. Inject explicit terminal/environment capabilities (`Console`, `ISystemEnvironment`) so tests exercise both TTY and non-TTY branches, and assert paths cross-platform via `POSIXPathMock.find_call_by_path` / `to_posix_path`.
- **Dependency Injection:** Mandate strict Constructor Injection for all core domain services; defaulting to null or resolving dynamically via a container is forbidden.
- **Deterministic Boundary & Anti-Pattern Enforcement:** Architectural layer boundaries (Core isolation from outer layers and adapter libraries), `spikes/` isolation, and banned test doubles (`mock.patch`, bare `MagicMock`) MUST be enforced via deterministic linter rules or CI `manual`-stage structural hooks rather than relying solely on prose documentation.
- **Centralized Configuration:** All user-tunable parameters MUST be centralized in `IConfigService`. Fixed safety/recovery bounds, calendar arithmetic, and UI animation frame definitions are the only permitted module-level constants.
- **Encoding, Serialization & Plaintext Prompts:** Explicitly specify `utf-8` for all file operations, validate primitives before serialization, and keep agent prompts and `MRP.md.j2` as literal plaintext without XML entity escaping.
- **Lazy Imports & Transient Resilience:** Import heavy libraries (`litellm`, `trafilatura`) lazily behind private getters for fast startup and test stability, and implement stateful retries in outbound remote adapters (`LLM`, `Web`) for transient failures.
- **Reporting & Type Checking:** Use Jinja2 macros for report modularity, and rely on static type checking (`mypy`) in CI rather than runtime type checks.
- **Debug Diagnostics:** Gate permanent diagnostics behind `if __debug__:` and composition-root toggles (never mid-logic environment checks), writing transient state to `.tmp/debug/`.
- **CI Pipeline:** Define two parallel jobs: 1) Blocking OS matrix test suite. 2) Non-blocking (continue-on-error: true) quality checks running fast formatters, linters, security/secret scanners, type checkers, and repository-wide structural checks (excluding sandboxes and third-party dependencies). The blocking test job MUST carry a wall-clock cap. The per-test CI budget MUST come from one shared test-harness constant, because the thread timeout method terminates an xdist worker outright. The watcher MUST read a verdict only from a settled run — it polls the run's own `status` until `completed` before reading the conclusion — because an in-progress run reports an empty conclusion that cannot be told apart from a missing one, and it MUST name the run plus the state it observed instead of printing an empty field as a verdict.
- **Pre-commit Hooks:** Local pre-commit MUST stay fast: scoped strictly to staged files and limited to fast auto-fixers (`ruff check --fix`, `ruff format`, whitespace/EOF fixers), `detect-secrets`, and `check-merge-conflict`. The heavier checks — static type-checking (`mypy`), security scanning (`bandit`, `pip-audit`), the automated DI boundary verifier (ensuring core domain logic has zero external DI container imports), the rules to ban bare mock objects, and the repository-wide structural checkers — are scoped to the non-default `manual` stage and run explicitly in CI's non-blocking quality job.
- **Post-commit Execution:** The full test suite runs in a post-commit hook as an unskippable safety net. The hook is defined in `.pre-commit-config.yaml` with `stages: [post-commit]`. The hook script lives at `.githooks/post-commit.py` (cross-platform Python). If tests fail, the commit is automatically reverted via `git reset --soft HEAD~1`, keeping changes staged for investigation. This ensures `--no-verify` cannot bypass the test gate. The hook MUST first skip automated git operations (`rebase-merge`, `rebase-apply`, `MERGE_HEAD`, `CHERRY_PICK_HEAD`) so that `git pull --rebase` cannot silently drop replayed commits.

- **Experimental Code:** The `spikes/` directory is for rapid, isolated experimentation (including `comms/`, `debug/`, `prototypes/`, `research/`, and `showcases/`) and is explicitly excluded from all quality gates (linting, types, complexity).

---

## Ubiquitous Language

The canonical domain vocabulary for TeDDy. Max 1 sentence per entry; no internal class names, numeric constants, or bug history.

- **Session:** A stateful, multi-turn collaboration sequence between a user and an agent persona persisted under `.teddy/sessions/<name>/`.
- **Turn:** A single discrete plan-execute cycle inside a session stored in a numbered directory containing `input.md`, `plan.md`, and `report.md`.
- **Agent Persona:** A specialized system prompt guiding a distinct phase of the software delivery lifecycle.
- **Plan:** An immutable Markdown artifact (`plan.md`) generated by an agent containing a structured rationale and either an action plan or a message.
- **Execution Report:** An immutable record (`report.md`) detailing the factual outcome, action logs, and validation errors of a turn.
- **Context Payload:** The forward-looking context document assembled for an upcoming turn, ordered with stable prefixes ahead of volatile runtime data.
- **Session Context:** The persistent set of file paths included across every turn in a session, seeded from `init.context`.
- **Turn Context:** The dynamic working set of file paths scoped strictly to the current turn and updated forward-looking by `READ` actions.
- **Session Root:** The directory of the active session used to separate the session's own history and resources from turn-scoped context.
- **Session Name:** The folder fragment after a session's timestamp prefix, preserving typed characters or slugified from the initial message as one portable path segment.
- **Session Slug:** The timestamp-stripped session folder fragment matched case-insensitively when resuming an existing session.
- **Action:** A single atomic operation within a plan (`CREATE`, `EDIT`, `EXECUTE`, `READ`, `RESEARCH`, `MOVE`, `DELETE`).
- **Execution Sequence:** The monotonic integer assigned when an action is dispatched or skipped so logs and reports preserve actual execution order.
- **Communicating Turn:** A turn that outputs a `## Message` instead of an `## Action Plan` for approval gates, user questions, or handoffs.
- **Plan Approval:** The startup flag determining whether the plan reviewer presents a plan for interactive batch approval before execution.
- **User Presence:** The runtime signal indicating whether a human is attached to a terminal and able to answer interactive prompts.
- **Prompt:** An interactive request for user input during a run, gated on user presence rather than plan approval.
- **Candidate:** A window of consecutive file lines scored against a `FIND` block to resolve edits and measure match ambiguity.
- **Token Usage:** The provider-reported prompt and cached token counts persisted per turn to track cumulative cache efficiency.
- **Web Content Cache:** The session-scoped store mapping each fetched URL to either its full response body or a single-line failure reason.
- **Web Content Service:** The coordinator that serves remote fetches through the session cache and applies caller-requested line caps.
- **Auto-Pruning:** The ordered heuristics that deselect turn-scoped context entries to stay within retention and token budgets.
- **Retention Ceiling:** The maximum number of distinct turns held in turn-scoped context before the oldest turns are dropped in batches.
- **Context Exclusion:** A `!`-prefixed manifest entry that subtracts its expanded path set from the resolved context roster.
- **Porcelain Join:** The mapping step that decodes git status paths and matches context rows by exact path first and nearest ancestor directory second.
- **Waiting Indicator:** The transient terminal spinner line showing elapsed time while a model generates a plan without polluting session logs.
- **Session Cost:** The total recorded USD spend for a session, rendered uniformly across surfaces or as an unknown placeholder when unrecorded.
- **Model Identity:** The model name and derived provider pair displayed from the effective model configuration.
- **Retry Window:** The monotonic-time recovery budget bounding how long transient completion failures may be retried.
- **Command Tree:** The process hierarchy spawned by a shell command that termination must stop as a whole on timeout or interrupt.

---

## Component Map

Architectural components organized by layer. Include only Ports (`core/ports/`), Core Services (`core/services/`), and Adapters (`adapters/inbound/`, `adapters/outbound/`). Exclude domain DTOs/value objects/exceptions (`core/domain/`), stateless utilities (`core/utils/`), and Test Harness modules (`tests/harness/`).

### Core Services

- **[ActionDispatcher](./core/services/action_dispatcher.md):** A service that resolves and executes a single action, delegating to the `ActionFactory`.
- **[ActionFactory](./core/services/action_factory.md):** A factory service that creates validated `Action` domain objects from raw plan data.
- **[WebContentService](./core/services/web_content_service.md):** The coordinator owning the single cached-fetch workflow behind context assembly, a READ on a URL, and the reviewer's URL preview.
- **[EditMatcher](./core/services/edit_matcher.md):** Heuristic block matcher that scores candidate windows and decides EDIT ambiguity.
- **[EditSimulator](./core/services/edit_simulator.md):** A pure service for applying a sequence of FIND/REPLACE edits to a string in memory.
- **[ContextService](./core/services/context_service.md):** The service that implements `IGetContextUseCase` by orchestrating outbound ports to gather and format project context.
- **[ExecutionOrchestrator](./core/services/execution_orchestrator.md):** The primary service that implements `IRunPlanUseCase`, managing the step-by-step execution of a parsed `Plan` object.
- **[InitService](./core/services/init_service.md):** The service that implements `IInitUseCase`, ensuring projects are initialized before command execution.
- **[PlanningService](./core/services/planning_service.md):** Orchestrates context gathering and LLM interaction to generate plans.
- **[SessionService](./core/services/session_service.md):** Implements `ISessionManager` to manage the filesystem structure and metadata for TeDDy sessions.
- **[PromptManager](./core/services/prompt_manager.md):** Resolves agent prompts and turn metadata for the session audit trail.
- **[SessionLoopGuard](./core/services/session_loop_guard.md):** Implements `ISessionLoopGuard`, resolving the turn and cost limits and returning a halt verdict with its reason.
- **[SessionLifecycleManager](./core/services/session_lifecycle_manager.md):** Owns the session turn boundary: the resume state machine, replan coordination, the one `report.md` writer, and the transition into the next turn.
- **[SessionOrchestrator](./core/services/session_orchestrator.md):** A wrapper service implementing the "Turn Transition Algorithm" and "Auto-Naming" logic.
- **[SessionPlanner](./core/services/session_planner.md):** Handles interactive turn planning and dynamic session renaming.
- **[SessionPruningService](./core/services/session_pruning_service.md):** Applies the auto-pruning heuristics (validation-failure pruning, the retention ceiling, the Turn-scope budget) to session context.
- **[SessionReplanner](./core/services/session_replanner.md):** Builds validation-failure reports, gathers failed resources, and triggers the replan turn while tolerating a nested empty completion.
- **[MarkdownPlanParser](./core/services/markdown_plan_parser.md):** A service that parses a Markdown plan string into a `Plan` domain object using a strict, single-pass AST traversal.
- **[Action Parser Strategies](./core/services/action_parser_strategies.md):** A set of strategy functions for parsing specific action types within a plan.
- **[Parser Metadata](./core/services/parser_metadata.md):** Specialized logic for extracting parameters from metadata lists and messages during plan parsing.
- **[Parser Infrastructure](./core/services/parser_infrastructure.md):** Low-level utilities for AST traversal, stream management, and path normalization used during plan parsing.
- **[MarkdownReportFormatter](./core/services/markdown_report_formatter.md):** Implements `IMarkdownReportFormatter` using the Jinja2 template engine to generate CLI reports.
- **[PlanValidator](./core/services/plan_validator.md):** Implements `IPlanValidator` using a strategy pattern to run pre-flight checks on a plan's actions.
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
