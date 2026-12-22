from __future__ import annotations

import logging
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Optional

import typer

from teddy_executor.core.domain.models import (
    ExecutionReport,
)
from teddy_executor.core.domain.models.exceptions import ConfigurationError
from teddy_executor.core.ports.outbound.config_service import IConfigService
from teddy_executor.core.ports.outbound.system_environment import ISystemEnvironment

if TYPE_CHECKING:
    from teddy_executor.core.ports.inbound.plan_parser import IPlanParser


app = typer.Typer()


@app.callback(invoke_without_command=True)
def main_callback(
    version: bool = typer.Option(
        False,
        "--version",
        help="Show the installed version.",
        is_eager=True,
    ),
) -> None:
    if version:
        from importlib.metadata import version as _get_version

        installed = _get_version("teddy-cli")
        typer.echo(f"TeDDy v{installed}")
        raise typer.Exit()


def get_container():
    from teddy_executor.container import get_container as _get_container

    return _get_container()


logging.basicConfig(
    level=logging.INFO,
    format="%(message)s",
    handlers=[logging.StreamHandler(sys.stderr)],
    force=True,
)


def _resolve_yolo(yolo: Optional[bool], config_service: IConfigService) -> bool:
    """Resolve the effective YOLO mode (single-sourced across commands).

    An explicit flag always wins (``--yolo`` / ``-y`` -> ``True``,
    ``--no-yolo`` / ``-n`` -> ``False``). When the flag is unset, the mode
    falls back to the ``yolo_default`` config setting (code default ``False``).
    """
    if yolo is not None:
        return yolo
    return bool(config_service.get_setting("yolo_default", False))


def _resolve_agent(agent: Optional[str], pipeline: bool) -> str:
    """Resolve the effective agent name (single-sourced across commands).

    An explicit ``--agent`` / ``-a`` value always wins. When the flag is
    unset, pipeline runs default to the action-first ``assistant`` agent;
    every other run defaults to ``pathfinder``.
    """
    if agent is not None:
        return agent
    return "assistant" if pipeline else "pathfinder"


def _resolve_setup_editor(
    system_env: ISystemEnvironment,
    require_approval: bool,
    message: Optional[str],
    pipeline: bool,
) -> bool:
    """Resolve whether the one-time editor setup should run (Slice 00-26).

    The editor gate keys on "will the session actually read the terminal"
    rather than on the approval (``require_approval``) flag: setup runs only when a
    terminal is attached (``system_env.isatty``), the run is not a pipeline,
    and the session will either enter the approval loop (``require_approval``) or
    block on the opening-message prompt (``message is None``). This lets a yolo
    run without ``-m`` configure its editor once, while fully-specified batch
    runs (``-y -m``), pipeline runs, and non-TTY (CI/piped) runs stay
    prompt-free.
    """
    return (
        system_env.isatty() and not pipeline and (require_approval or message is None)
    )


def _resolve_setup_api_key(
    system_env: ISystemEnvironment,
    pipeline: bool,
) -> bool:
    """Resolve whether the interactive LLM API-key setup should run.

    Unlike the optional editor, the LLM API key is REQUIRED, so its gate is
    deliberately WIDER: setup runs whenever a terminal is attached and the run
    is not a pipeline. There is intentionally no ``require_approval``/``-m`` clause --
    a fully-specified batch run (``-y -m``) on a TTY still prompts, because the
    session cannot proceed without a key. Pipeline runs remain the clean
    automation path (they hard-error by design).
    """
    return system_env.isatty() and not pipeline


def _display_init_drift(container) -> None:
    """Print the prompt/template drift advice after bare ``teddy init``.

    Bare ``teddy init`` reuses the SAME advice ``teddy start`` prints, so its
    "unchanged" summary cannot mislead: it flags drifted prompts and missing
    templates and names the actionable ``teddy init prompts`` /
    ``teddy init templates`` commands. The helper is imported lazily, and it is
    advisory only -- it never blocks the command.
    """
    from teddy_executor.adapters.inbound.session_cli_handlers import (
        _display_drift_notification,
    )

    _display_drift_notification(container)


def _resolve_config_or_exit(container) -> IConfigService:
    """Resolve the config service, failing fast on an invalid configuration.

    A value that cannot be coerced to its declared type raises
    ``ConfigurationError`` during adapter construction. Printing the message
    and exiting keeps the failure visible instead of escaping as a traceback.
    """
    try:
        return container.resolve(IConfigService)
    except ConfigurationError as error:
        typer.secho(f"Error: {error}", fg=typer.colors.RED, err=True)
        raise typer.Exit(code=1) from error


def _ensure_project_initialized(container, root_dir: str | None = None) -> None:
    """Lazily performs project anchoring and initialization.

    If root_dir is provided, uses that path as the root. Otherwise, finds
    the nearest parent containing .teddy/ via find_project_root().
    """
    from teddy_executor.adapters.inbound.cli_helpers import find_project_root
    from teddy_executor.core.ports.outbound.file_system_manager import (
        IFileSystemManager,
    )
    from teddy_executor.core.ports.outbound.repo_tree_generator import (
        IRepoTreeGenerator,
    )
    from teddy_executor.adapters.outbound.local_file_system_adapter import (
        LocalFileSystemAdapter,
    )
    from teddy_executor.adapters.outbound.local_repo_tree_generator import (
        LocalRepoTreeGenerator,
    )
    from teddy_executor.core.ports.inbound.init import IInitUseCase
    from teddy_executor.core.ports.outbound.config_service import IConfigService
    from teddy_executor.adapters.outbound.yaml_config_adapter import YamlConfigAdapter
    from punq import Scope

    if root_dir is None:
        root = str(find_project_root())
    else:
        root = root_dir
    c = container

    regs = getattr(c.registrations, "_Registry__registrations", {})

    def is_override(service_type) -> bool:
        reg_list = regs.get(service_type)
        return any(
            reg.scope == Scope.singleton or hasattr(reg, "instance")
            for reg in (reg_list or [])
        )

    if not is_override(IFileSystemManager):
        c.register(IFileSystemManager, LocalFileSystemAdapter, root_dir=root)
    if not is_override(IRepoTreeGenerator):
        # Forward the configured depth through a lazy factory. The anchoring
        # step runs before configuration resolution finishes, so the depth is
        # read at resolve time instead of at registration time.
        c.register(
            IRepoTreeGenerator,
            factory=lambda: LocalRepoTreeGenerator(
                root_dir=root,
                max_depth=c.resolve(IConfigService).get_setting("context.max_depth", 3),
                max_children=c.resolve(IConfigService).get_setting(
                    "context.max_children", 20
                ),
            ),
            scope=Scope.transient,
        )
    if not is_override(IConfigService):
        c.register(IConfigService, YamlConfigAdapter, root_dir=root)

    c.resolve(IInitUseCase).ensure_initialized()


# Shared Typer options to reduce duplication for jscpd
OPT_NO_COPY = typer.Option(
    False, "--no-copy", help="Do not copy the output to the clipboard."
)
OPT_PIPELINE = typer.Option(
    False,
    "--pipeline",
    "-p",
    help="Pipeline mode: skip the plan review, requires -m, exits after first ## Message.",
)
OPT_MAX_TURNS = typer.Option(
    None,
    "--max-turns",
    help="Maximum turns for a yolo run (overrides config).",
)
OPT_MAX_COST = typer.Option(
    None,
    "--max-cost",
    help="Maximum session cost in dollars for a yolo run.",
)


@app.command()
def start(  # noqa: PLR0913
    name: Optional[str] = typer.Argument(None, help="The name of the new session."),
    agent: Optional[str] = typer.Option(
        None,
        "--agent",
        "-a",
        help=(
            "Agent prompt to use. Defaults to 'pathfinder' "
            "('assistant' in pipeline mode)."
        ),
    ),
    yolo: Optional[bool] = typer.Option(
        None,
        "--yolo/--no-yolo",
        "-y/-n",
        help=(
            "Skip the plan review and execute all actions. "
            "--no-yolo / -n reviews the plan first (default)."
        ),
    ),
    pipeline: bool = OPT_PIPELINE,
    no_copy: bool = OPT_NO_COPY,
    message: Optional[str] = typer.Option(
        None, "-m", "--message", help="Instruction for the first turn."
    ),
    context: Optional[list[str]] = typer.Option(
        None,
        "--context",
        "-c",
        help=(
            "Additional files/dirs for context. Repeatable (-c a.py -c b.md); "
            'comma-separated values are also accepted (-c "a.py,b.md").'
        ),
    ),
    model: Optional[str] = typer.Option(
        None,
        "--model",
        help=(
            "Override the configured model for this session; "
            "the override persists across resumes."
        ),
    ),
    mode: Optional[str] = typer.Option(
        None,
        "--mode",
        help="Action mode restricting the plan actions the agent may use.",
    ),
    max_turns: Optional[int] = OPT_MAX_TURNS,
    max_cost: Optional[float] = OPT_MAX_COST,
):
    """
    Initializes a new session directory and bootstraps it for Turn 1.
    """
    from teddy_executor.adapters.inbound.session_cli_handlers import handle_new_session

    container = get_container()
    _ensure_project_initialized(container)
    config_service = _resolve_config_or_exit(container)

    from teddy_executor.adapters.inbound.cli_helpers import normalize_context_values

    additional_context = normalize_context_values(context)

    require_approval = not (_resolve_yolo(yolo, config_service) or pipeline)
    system_env = container.resolve(ISystemEnvironment)
    handle_new_session(
        container=container,
        name=name,
        agent=_resolve_agent(agent, pipeline),
        require_approval=require_approval,
        setup_editor=_resolve_setup_editor(
            system_env,
            require_approval=require_approval,
            message=message,
            pipeline=pipeline,
        ),
        setup_api_key=_resolve_setup_api_key(system_env, pipeline=pipeline),
        no_copy=no_copy,
        message=message,
        pipeline=pipeline,
        additional_context=additional_context,
        model=model,
        mode=mode,
        max_turns=max_turns,
        max_cost=max_cost,
    )


init_app = typer.Typer()


@init_app.callback(invoke_without_command=True)
def init_callback(ctx: typer.Context):
    """
    Initializes the .teddy directory and pre-warms heavy imports for faster startup.
    """
    from teddy_executor.adapters.inbound.cli_helpers import prewarm_imports
    from teddy_executor.core.ports.inbound.init import IInitUseCase

    container = get_container()
    _ensure_project_initialized(container, root_dir=str(Path.cwd()))
    prewarm_imports()
    # Auto-login would trigger here once `teddy login` is implemented (no-op for now)
    if ctx.invoked_subcommand is not None:
        # A subcommand (e.g., prompts, config) will handle its own initialization
        # and output. Skip the full summary to avoid conflicting messages.
        return
    init_use_case = container.resolve(IInitUseCase)
    summary = init_use_case.ensure_initialized()
    typer.echo(f"TeDDy initialized in .teddy folder. {summary}")
    _display_init_drift(container)


@init_app.command()
def prompts():
    """
    Overwrites bundled prompt Markdown files in .teddy/prompts/ with defaults.
    """
    from teddy_executor.core.ports.inbound.init import IInitUseCase

    container = get_container()
    init_use_case = container.resolve(IInitUseCase)
    status = init_use_case.ensure_prompts_initialized(overwrite=True)
    typer.echo(status)


@init_app.command()
def config():
    """
    Overwrites config.yaml, .gitignore, and init.context with defaults.
    """
    from teddy_executor.core.ports.inbound.init import IInitUseCase

    container = get_container()
    init_use_case = container.resolve(IInitUseCase)
    status = init_use_case.ensure_config_initialized(overwrite=True)
    typer.echo(status)


@init_app.command()
def templates():
    """
    Overwrites bundled Markdown templates in docs/templates/ with defaults.
    """
    from teddy_executor.core.ports.inbound.init import IInitUseCase

    container = get_container()
    init_use_case = container.resolve(IInitUseCase)
    status = init_use_case.ensure_templates_initialized(overwrite=True)
    typer.echo(status)


app.add_typer(
    init_app,
    name="init",
    help="Initialize .teddy directory, prompts, configuration, or templates.",
)


@app.command()
def version() -> None:
    """Show the installed version."""
    from importlib.metadata import version as _get_version

    installed = _get_version("teddy-cli")
    typer.echo(f"TeDDy v{installed}")


@app.command()
def update(
    experimental: bool = typer.Option(
        False,
        "--experimental",
        help="Include pre-release (dev) builds in the update check.",
    ),
):
    """Checks PyPI for the latest version of TeDDy and displays upgrade
    instructions. Does not upgrade automatically."""
    from teddy_executor.core.services.update_checker import (
        get_current_version,
        fetch_latest_version,
        compare_versions,
        is_prerelease,
        resolve_index_url,
    )

    # The check resolves configuration read-only: it never anchors or
    # initializes a project, so a missing `.teddy/config.yaml` falls back to
    # the bundled defaults and the official endpoint.
    container = get_container()
    config_service = _resolve_config_or_exit(container)
    index_url = resolve_index_url(config_service.get_setting("update.index_url"))

    # Dev pre-releases are published to PyPI (see .github/workflows/publish.yml),
    # so --experimental only widens the check to include prereleases.
    latest = fetch_latest_version(index_url, stable_only=not experimental)

    if latest is None:
        typer.echo("Could not check for updates: network error.")
        return

    current = get_current_version()

    needs_update = compare_versions(current, latest)
    is_channel_switch = False
    if not needs_update:
        # If current is a pre-release and the latest is stable, allow downgrade
        # to the stable channel
        if is_prerelease(current) and not is_prerelease(latest):
            is_channel_switch = True

    if not needs_update and not is_channel_switch:
        typer.echo(f"You are already running the latest version ({current}).")
        return

    if is_channel_switch:
        typer.echo(f"You are running the latest experimental version ({current}).")
        typer.echo(
            "To switch to the stable release, run: uv tool install teddy-cli --force"
        )
        typer.echo("To apply prompt updates, run: teddy init prompts")
    elif experimental:
        typer.echo(f"A new experimental version {latest} is available.")
        typer.echo("To upgrade, run: uv tool upgrade teddy-cli --prerelease allow")
        typer.echo("To apply prompt updates, run: teddy init prompts")
    else:
        typer.echo(f"A new version {latest} is available.")
        # A pre-release install follows the pre-release channel recorded in
        # its receipt, so a bare `uv tool upgrade` would overshoot to a newer
        # dev release instead of the announced stable. `--prerelease disallow`
        # lands on the stable and preserves the recorded install source that a
        # forced reinstall discards.
        if is_prerelease(current):
            typer.echo(
                "To upgrade, run: uv tool upgrade teddy-cli --prerelease disallow"
            )
        else:
            typer.echo("To upgrade, run: uv tool upgrade teddy-cli")
        typer.echo("To apply prompt updates, run: teddy init prompts")


@app.command()
def context(
    no_copy: bool = typer.Option(
        False,
        "--no-copy",
        help="Do not copy the output to the clipboard.",
    ),
    context: Optional[list[str]] = typer.Option(
        None,
        "--context",
        "-c",
        help=(
            "Additional files/dirs for context. Repeatable (-c a.py -c b.md); "
            'comma-separated values are also accepted (-c "a.py,b.md").'
        ),
    ),
    only: bool = typer.Option(
        False,
        "--only",
        help="Export only the --context values, skipping the default set.",
    ),
):
    """
    Gathers and displays project context (file tree + file contents).

    All operations respect the project's root-relative path conventions.
    """
    from teddy_executor.adapters.inbound.session_cli_handlers import (
        handle_context_gathering,
    )

    container = get_container()
    _ensure_project_initialized(container)
    from teddy_executor.adapters.inbound.cli_helpers import normalize_context_values

    additional_context = normalize_context_values(context)
    handle_context_gathering(container, no_copy, additional_context, only)


@app.command(name="get-prompt")
def get_prompt(
    prompt_name: str = typer.Argument(..., help="The name of the prompt to retrieve."),
    no_copy: bool = typer.Option(
        False, "--no-copy", help="Do not copy the output to the clipboard."
    ),
    mode: Optional[str] = typer.Option(
        None,
        "--mode",
        help="Action mode whose allow-list filters the composed prompt.",
    ),
):
    """
    Retrieves and displays the composed system prompt for a specified agent.

    The output matches the system prompt the agent actually receives: the
    agent-specific content and the shared Markdown MRP base prompt, separated
    by a Markdown horizontal rule.
    """
    from teddy_executor.adapters.inbound.cli_helpers import echo_and_copy
    from teddy_executor.core.domain.models.exceptions import TeddyError
    from teddy_executor.core.ports.outbound.prompt_manager import IPromptManager
    from teddy_executor.core.utils.action_modes import (
        allowed_actions_for,
        resolve_action_mode,
    )
    from teddy_executor.prompts import list_prompt_names

    container = get_container()
    config_service = container.resolve(IConfigService)
    try:
        resolved_mode = resolve_action_mode(config_service, explicit_mode=mode)
    except TeddyError as error:
        typer.echo(f"Error: {error}", err=True)
        raise typer.Exit(code=1)
    allowed_actions = allowed_actions_for(resolved_mode)
    prompt_manager = container.resolve(IPromptManager)
    prompt_content = prompt_manager.compose_system_prompt(
        prompt_name,
        **({"allowed_actions": allowed_actions} if allowed_actions is not None else {}),
    )

    if prompt_content:
        echo_and_copy(prompt_content, no_copy)
    else:
        available = list_prompt_names()
        if available:
            msg = f"Error: Prompt '{prompt_name}' not found. Available prompts: {', '.join(available)}"
        else:
            msg = f"Error: Prompt '{prompt_name}' not found."
        typer.echo(msg, err=True)
        raise typer.Exit(code=1)


def create_parser_for_plan(plan_content: str) -> IPlanParser:
    """
    Factory function to determine which plan parser to use.
    """
    # Legacy YAML plans are deprecated. Only Markdown is supported.
    return get_container().resolve(IPlanParser)


@app.command()
def resume(  # noqa: PLR0913
    path: Optional[str] = typer.Argument(None, help="Path to session or turn."),
    yolo: Optional[bool] = typer.Option(
        None,
        "--yolo/--no-yolo",
        "-y/-n",
        help=(
            "Skip the plan review and execute all actions. "
            "--no-yolo / -n reviews the plan first (default)."
        ),
    ),
    no_copy: bool = OPT_NO_COPY,
    model: Optional[str] = typer.Option(
        None,
        "--model",
        help=(
            "Override the configured model for this session; "
            "the override persists across resumes."
        ),
    ),
    mode: Optional[str] = typer.Option(
        None,
        "--mode",
        help="Action mode restricting the plan actions the agent may use.",
    ),
    agent: Optional[str] = typer.Option(
        None,
        "--agent",
        "-a",
        help="Switch to a different agent persona for this session.",
    ),
    message: Optional[str] = typer.Option(
        None,
        "--message",
        "-m",
        help=(
            "Inject a user request/reply without interactive prompting "
            "(e.g. to continue after interrupting a --yolo run)."
        ),
    ),
    pipeline: bool = OPT_PIPELINE,
    max_turns: Optional[int] = OPT_MAX_TURNS,
    max_cost: Optional[float] = OPT_MAX_COST,
):
    """
    Intelligently resumes the last turn of a session or starts a new one.
    """
    from teddy_executor.adapters.inbound.session_cli_handlers import (
        handle_resume_session,
    )

    container = get_container()
    _ensure_project_initialized(container)
    config_service = _resolve_config_or_exit(container)

    require_approval = not (_resolve_yolo(yolo, config_service) or pipeline)
    system_env = container.resolve(ISystemEnvironment)
    handle_resume_session(
        container=container,
        path=path,
        require_approval=require_approval,
        setup_editor=_resolve_setup_editor(
            system_env,
            require_approval=require_approval,
            message=message,
            pipeline=pipeline,
        ),
        setup_api_key=_resolve_setup_api_key(system_env, pipeline=pipeline),
        no_copy=no_copy,
        model=model,
        mode=mode,
        agent=agent,
        message=message,
        pipeline=pipeline,
        max_turns=max_turns,
        max_cost=max_cost,
    )


@app.command()
def execute(  # noqa: PLR0913
    plan_file: Optional[Path] = typer.Argument(
        None, help="Root-relative path to the plan file (.md).", show_default=False
    ),
    yolo: Optional[bool] = typer.Option(
        None,
        "--yolo/--no-yolo",
        "-y/-n",
        help=(
            "Skip the plan review and execute all actions. "
            "--no-yolo / -n reviews the plan first (default)."
        ),
    ),
    no_copy: bool = OPT_NO_COPY,
    plan_content: Optional[str] = typer.Option(
        None, "--plan-content", help="Plan content.", show_default=False
    ),
    message: Optional[str] = typer.Option(
        None, "-m", "--message", help="Optional instruction for the report."
    ),
    mode: Optional[str] = typer.Option(
        None,
        "--mode",
        help="Action mode restricting the plan actions for this invocation.",
    ),
):
    """
    Executes a Markdown plan file (from path or clipboard) and generates an execution report.
    """
    from teddy_executor.adapters.inbound.cli_helpers import (
        create_failure_report,
        get_plan_content,
        handle_interrupt,
        handle_report_output,
    )
    from teddy_executor.adapters.inbound.interrupt_scope import interrupt_scope
    from teddy_executor.core.domain.models.exceptions import TeddyError
    from teddy_executor.core.ports.inbound.plan_parser import InvalidPlanError
    from teddy_executor.core.ports.inbound.run_plan_use_case import IRunPlanUseCase
    from teddy_executor.core.ports.outbound.quit_key_listener import IQuitKeyListener
    from teddy_executor.core.ports.outbound.user_interactor import IUserInteractor
    from teddy_executor.core.utils.action_modes import (
        allowed_actions_for,
        resolve_action_mode,
    )
    from teddy_executor.core.utils.interrupt_guard import InterruptGuard

    report: Optional[ExecutionReport] = None
    start_time = datetime.now(timezone.utc)

    container = get_container()
    _ensure_project_initialized(container)
    config_service = container.resolve(IConfigService)
    interrupt_guard = container.resolve(InterruptGuard)
    quit_listener = container.resolve(IQuitKeyListener)
    system_env = container.resolve(ISystemEnvironment)
    user_interactor = container.resolve(IUserInteractor)

    try:
        with interrupt_scope(interrupt_guard, quit_listener):
            try:
                final_plan_content = get_plan_content(plan_content, plan_file)
                resolved_mode = resolve_action_mode(config_service, explicit_mode=mode)
                allowed_actions = allowed_actions_for(resolved_mode)
                orchestrator = container.resolve(IRunPlanUseCase)

                report = orchestrator.execute(
                    plan_content=final_plan_content,
                    plan_path=str(plan_file) if plan_file else None,
                    require_approval=not _resolve_yolo(yolo, config_service),
                    message=message,
                    **(
                        {"allowed_actions": allowed_actions}
                        if allowed_actions is not None
                        else {}
                    ),
                )

            except (InvalidPlanError, NotImplementedError) as e:
                report = create_failure_report(
                    e, start_time, container, plan_content=final_plan_content
                )
            except TeddyError as e:
                typer.echo(f"Error: {e}", err=True)
                raise typer.Exit(code=1)

            # A mid-execution press drains instead of raising, so the
            # announcement cannot come from the exception path alone. A
            # stateless run has no session to proceed in, so a terminal-attached
            # press announces the message instead of asking for a reply.
            if interrupt_guard.interrupted.is_set():
                handle_interrupt(
                    interrupt_guard,
                    user_interactor,
                    system_env,
                    can_continue=False,
                )

            handle_report_output(container, report, no_copy)
    except KeyboardInterrupt:
        handle_interrupt(
            interrupt_guard,
            user_interactor,
            system_env,
            can_continue=False,
        )


if __name__ == "__main__":
    app()
