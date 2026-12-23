import logging
import os
import shutil
import subprocess  # nosec B404
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Sequence

import typer
from punq import Container

from teddy_executor.core.ports.inbound.get_context_use_case import IGetContextUseCase
from teddy_executor.core.ports.inbound.init import IInitUseCase
from teddy_executor.core.ports.inbound.run_plan_use_case import IRunPlanUseCase
from teddy_executor.core.ports.outbound.session_manager import ISessionManager
from teddy_executor.core.ports.outbound.system_environment import ISystemEnvironment
from teddy_executor.core.domain.models.config_schema import (
    resolve_agent_llm_overrides,
    resolve_effective_model,
)
from teddy_executor.core.domain.models.session import SessionOptions
from teddy_executor.core.ports.outbound.user_interactor import IUserInteractor
from teddy_executor.core.ports.outbound.session_loop_guard import ISessionLoopGuard
from teddy_executor.core.ports.outbound.config_service import IConfigService
from teddy_executor.core.ports.outbound.file_system_manager import IFileSystemManager
from teddy_executor.core.ports.outbound.session_repository import ISessionRepository
from teddy_executor.core.utils.interrupt_guard import InterruptGuard
from teddy_executor.core.utils.paths import validate_session_segment
from teddy_executor.core.utils.string import canonical_agent_name, slugify
from teddy_executor.adapters.inbound.cli_formatter import format_project_context
from teddy_executor.adapters.inbound.cli_helpers import (
    echo_and_copy,
    find_project_root,
)
from teddy_executor.adapters.inbound.interrupt_scope import interrupt_scope
from teddy_executor.adapters.outbound.console_tooling import ConsoleToolingHelper
from teddy_executor.core.services.update_checker import (
    background_check,
    compare_versions,
    get_current_version,
    is_prerelease,
    read_update_cache,
    resolve_index_url,
)


logger = logging.getLogger(__name__)


_HOOK_TYPES = ("pre-commit", "post-commit")
_HOOK_IMPL_FLAG = "hook-impl"
_HOOK_CONFIG_FLAG = "--config=.pre-commit-config.yaml"


def _resolve_hooks_dir(
    run_func: Optional[Callable[..., Any]] = None,
) -> Optional[Path]:
    """Resolve the git hooks directory using git's own answer.

    Returns None when unresolvable (not a repository, git CLI failure,
    or an unexpected result shape) — the caller falls back to the real
    install. Using git's own resolution guarantees the guard inspects
    the same directory `pre-commit install` writes to. Relative output
    is anchored against the current working directory (git semantics).
    """
    # Explicit decoding keeps a non-UTF-8 path byte from raising mid-read,
    # which the guard would swallow as an unresolvable hooks directory.
    # The runner defaults to subprocess.run at call time, so tests inject
    # a replacement instead of patching the module global.
    runner = run_func or subprocess.run
    try:
        result = runner(  # nosec B603 B607
            ["git", "rev-parse", "--git-path", "hooks"],
            check=True,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )
    except (subprocess.CalledProcessError, OSError, ValueError):
        logger.debug("hooks directory resolution failed", exc_info=True)
        return None
    # Test doubles may return None or Mock stdout; treat any non-string
    # result as unresolvable so the caller falls back safely.
    stdout = getattr(result, "stdout", None)
    if not isinstance(stdout, str) or not stdout.strip():
        return None
    hooks_path = Path(stdout.strip())
    if not hooks_path.is_absolute():
        hooks_path = Path.cwd() / hooks_path
    return hooks_path


def _parse_shim_properties(lines: list[str]) -> tuple[Optional[str], Optional[str]]:
    """Extracts (install_python, args) from shim lines.

    Returns (None, None) when either the INSTALL_PYTHON or the ARGS
    declaration is absent (foreign or malformed shim content).
    """
    install_line = next(
        (line for line in lines if line.startswith("INSTALL_PYTHON=")), None
    )
    args_line = next(
        (
            line
            for line in lines
            if line.startswith("ARGS=(") and line.rstrip().endswith(")")
        ),
        None,
    )
    if install_line is None or args_line is None:
        return None, None
    install_python = install_line.removeprefix("INSTALL_PYTHON=").strip()
    args = args_line.removeprefix("ARGS=(").rstrip().removesuffix(")")
    return install_python, args


def _shim_is_current(hooks_dir: Path, hook_type: str) -> bool:
    """Per-shim property check (prototype-validated).

    Each shim must: exist, embed an INSTALL_PYTHON path that exists on
    disk, declare hook-impl, declare --config=.pre-commit-config.yaml,
    and declare its OWN --hook-type=<type>. Byte-comparison is rejected
    (install methods vary only in the interpreter path); any mismatch
    means the real install must run.
    """
    shim = hooks_dir / hook_type
    if not shim.is_file():
        return False
    try:
        lines = shim.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return False
    install_python, args = _parse_shim_properties(lines)
    if install_python is None or args is None:
        return False
    if not install_python or not Path(install_python).exists():
        return False
    return (
        _HOOK_IMPL_FLAG in args
        and _HOOK_CONFIG_FLAG in args
        and f"--hook-type={hook_type}" in args
    )


def _workspace_notice(verbose: bool, message: str, color: str) -> None:
    """Emit one workspace maintenance line only when ``verbose`` is set.

    The start path always requests verbose output, so every repair outcome is
    visible there. The gate lets a caller run the repairs without banner noise."""
    if verbose:
        typer.secho(message, fg=color, err=True)


def _ensure_commit_hooks(verbose: bool = True) -> None:
    """Install pre-commit hooks if config exists and CLI is available.

    The repair runs whether or not ``verbose`` is set; only the green and
    yellow banner lines are gated."""
    config_path = Path.cwd() / ".pre-commit-config.yaml"
    if not config_path.exists():
        _workspace_notice(
            verbose, "⚠ No pre-commit hooks configured", typer.colors.YELLOW
        )
        return
    try:
        pre_commit_path = shutil.which("pre-commit")
    except (OSError, AttributeError):
        logger.debug("pre-commit CLI lookup failed", exc_info=True)
        _workspace_notice(
            verbose, "⚠ Could not check for pre-commit CLI", typer.colors.YELLOW
        )
        return
    if not pre_commit_path:
        _workspace_notice(verbose, "⚠ pre-commit CLI not found", typer.colors.YELLOW)
        return
    hooks_dir = _resolve_hooks_dir()
    if hooks_dir is not None and all(
        _shim_is_current(hooks_dir, hook_type) for hook_type in _HOOK_TYPES
    ):
        _workspace_notice(verbose, "✓ pre-commit hooks installed", typer.colors.GREEN)
        return
    try:
        subprocess.run(  # nosec B603 B607
            ["pre-commit", "install", "-f", "-t", "pre-commit", "-t", "post-commit"],
            check=True,
            capture_output=True,
        )
    except subprocess.CalledProcessError:
        logger.debug("pre-commit install failed", exc_info=True)
        _workspace_notice(verbose, "⚠ pre-commit install failed", typer.colors.YELLOW)
        return
    _workspace_notice(verbose, "✓ pre-commit hooks installed", typer.colors.GREEN)


def _check_git_initialized(verbose: bool = True) -> None:
    """Verify git repository status. Auto-initializes if not a repo.

    The repair runs whether or not ``verbose`` is set; only the banner lines
    are gated. Only checks the current working directory for a `.git` marker.
    Does NOT walk up parent directories."""
    try:
        git_path = shutil.which("git")
    except (OSError, AttributeError):
        logger.debug("git CLI lookup failed", exc_info=True)
        _workspace_notice(verbose, "⚠ Could not check for git CLI", typer.colors.YELLOW)
        return
    if not git_path:
        _workspace_notice(verbose, "⚠ Git CLI not found", typer.colors.YELLOW)
        return
    # Check if CWD itself contains a .git marker (directory or file)
    if (Path.cwd() / ".git").exists():
        _workspace_notice(verbose, "✓ Git repository detected", typer.colors.GREEN)
        return
    # No local .git found – auto-initialize
    try:
        subprocess.run(["git", "init"], check=True, capture_output=True)  # nosec B603 B607
    except subprocess.CalledProcessError:
        logger.debug("git init failed", exc_info=True)
        _workspace_notice(verbose, "⚠ git init failed", typer.colors.YELLOW)
        return
    _workspace_notice(verbose, "✓ Git repository initialized", typer.colors.GREEN)


def _run_health_checks(config_service: IConfigService, verbose: bool = True) -> None:
    """Run each workspace health check the toggles allow on session start.

    Only the start path invokes this helper, so a resumed session never repairs
    the workspace. A disabled step is skipped without a warning, because the
    setting is the user's own choice and needs no reminder. ``verbose`` is
    forwarded to both helpers so a caller can run the repairs without their
    banner lines.
    """
    if config_service.get_setting("workspace.pre-commit", True):
        _ensure_commit_hooks(verbose=verbose)
    if config_service.get_setting("workspace.init", True):
        _check_git_initialized(verbose=verbose)


_GIT_PULL_TIMEOUT_SECONDS = 15
_PULL_DETACHED_HEAD_WARNING = "⚠ Workspace pull skipped: detached HEAD."
_PULL_NO_UPSTREAM_WARNING = "⚠ Workspace pull skipped: no upstream branch."
_PULL_IN_PROGRESS_WARNING = "⚠ Workspace pull skipped: Git operation in progress."
_PULL_NOT_A_REPOSITORY_WARNING = "⚠ Workspace pull skipped: not a Git repository."
_PULL_FAILED_WARNING = "⚠ Workspace pull failed."
_PULL_GIT_UNAVAILABLE_WARNING = "⚠ Workspace pull failed: git is unavailable."
_PULL_TIMEOUT_WARNING = (
    f"⚠ Workspace pull timed out after {_GIT_PULL_TIMEOUT_SECONDS}s."
)
_PULL_UP_TO_DATE_NOTICE = "✓ Workspace up-to-date with remote"
_IN_PROGRESS_GIT_MARKERS = (
    "rebase-merge",
    "rebase-apply",
    "MERGE_HEAD",
    "CHERRY_PICK_HEAD",
)


def _warn_pull(message: str) -> None:
    """Print one yellow pull warning.

    The shared preamble owns the separator blank line before
    ``Checking configurations...``, so this line carries no trailing blank.
    """
    typer.secho(message, fg=typer.colors.YELLOW, err=True)


def _pull_workspace_on_start(
    config_service: IConfigService,
    run_func: Optional[Callable[..., Any]] = None,
) -> None:
    """Fast-forward the workspace before starting a new session.

    The pull runs only when ``workspace.pull`` is enabled, so a disabled toggle
    stays silent because the user opted out. Every other outcome warns once and
    names its cause, so a skipped or failed pull never carries a checkmark. A
    detached HEAD, a missing upstream, an in-progress operation, a dirty
    worktree, or a missing repository reports why the workspace stayed
    unchanged. A failed pull, a timeout, or an unavailable git binary reports
    the failure. A successful fast-forward names the number of commits it
    moved, and a pull that moves no commit confirms the workspace is up to
    date.

    The Git process is injected through ``run_func`` so every decision is
    testable without spawning a real repository.
    """
    if not config_service.get_setting("workspace.pull", True):
        return
    if not (Path.cwd() / ".git").exists():
        _warn_pull(_PULL_NOT_A_REPOSITORY_WARNING)
        return
    git_run = run_func or subprocess.run
    try:
        _fast_forward_workspace(git_run)
    except subprocess.TimeoutExpired:
        _warn_pull(_PULL_TIMEOUT_WARNING)
    except OSError:
        _warn_pull(_PULL_GIT_UNAVAILABLE_WARNING)


def _fast_forward_workspace(git_run: Callable[..., Any]) -> None:
    """Run the pull decision table through the injected Git runner.

    Each precondition is probed before the pull so an unsafe state never
    reaches ``git pull``. Every skip reports its cause as one warning, so the
    user always sees a pull outcome.
    """
    skip_message = _pull_skip_message(git_run)
    if skip_message is not None:
        _warn_pull(skip_message)
        return
    before = _read_head(git_run)
    result = git_run(
        ["git", "pull", "--ff-only"],
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        capture_output=True,
        text=True,
        timeout=_GIT_PULL_TIMEOUT_SECONDS,
    )
    if result.returncode != 0:
        _warn_pull(_PULL_FAILED_WARNING)
        return
    _report_fast_forward(git_run, before, _read_head(git_run))


def _pull_skip_message(git_run: Callable[..., Any]) -> Optional[str]:
    """Return the warning text for a skip, or None when the pull may proceed.

    Every skip names its own cause, because the user needs to know why the
    workspace stayed unchanged. A dirty worktree reports how many tracked
    files block the fast-forward.
    """
    git_dir = Path.cwd() / ".git"
    if any((git_dir / marker).exists() for marker in _IN_PROGRESS_GIT_MARKERS):
        return _PULL_IN_PROGRESS_WARNING
    detached = git_run(
        ["git", "symbolic-ref", "-q", "HEAD"],
        capture_output=True,
        timeout=_GIT_PULL_TIMEOUT_SECONDS,
    )
    if detached.returncode != 0:
        return _PULL_DETACHED_HEAD_WARNING
    upstream = git_run(
        ["git", "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"],
        capture_output=True,
        timeout=_GIT_PULL_TIMEOUT_SECONDS,
    )
    if upstream.returncode != 0:
        return _PULL_NO_UPSTREAM_WARNING
    status = git_run(
        ["git", "status", "--porcelain"],
        capture_output=True,
        text=True,
        timeout=_GIT_PULL_TIMEOUT_SECONDS,
    )
    # Porcelain prints exactly one line per tracked path, so the line count is
    # the file count. A path that is both staged and modified still yields one
    # line with two status columns.
    tracked_changes = [
        line
        for line in status.stdout.splitlines()
        if line and not line.startswith("??")
    ]
    if tracked_changes:
        return _format_uncommitted_warning(len(tracked_changes))
    return None


def _format_uncommitted_warning(count: int) -> str:
    """Name how many tracked files block the fast-forward."""
    noun = "file" if count == 1 else "files"
    return f"⚠ Workspace pull skipped: {count} uncommitted {noun}."


def _read_head(git_run: Callable[..., Any]) -> str:
    """Read the current commit id through the injected Git runner."""
    return git_run(
        ["git", "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        timeout=_GIT_PULL_TIMEOUT_SECONDS,
    ).stdout.strip()


def _report_fast_forward(git_run: Callable[..., Any], before: str, after: str) -> None:
    """Report the pull outcome so the user always sees a result.

    A fast-forward names the number of moved commits. A pull that moves no
    commit confirms the workspace is already up to date.
    """
    commits = 0
    if after != before:
        count_output = git_run(
            ["git", "rev-list", "--count", f"{before}..{after}"],
            capture_output=True,
            text=True,
            timeout=_GIT_PULL_TIMEOUT_SECONDS,
        ).stdout.strip()
        commits = int(count_output) if count_output else 0
    if commits <= 0:
        typer.secho(_PULL_UP_TO_DATE_NOTICE, fg=typer.colors.GREEN, err=True)
        return
    noun = "commit" if commits == 1 else "commits"
    typer.secho(
        f"✓ Workspace fast-forwarded ({commits} {noun})",
        fg=typer.colors.GREEN,
        err=True,
    )


def _update_cache_path() -> Path:
    """Resolve the project-local cache file that carries the latest version."""
    return find_project_root() / ".teddy" / ".update_cache.json"


def _start_background_update_check(container: Container) -> None:
    """Start the daemon version fetch that fills the cache for the next run.

    The fetch never blocks startup and never prints. The configured source
    resolves before the thread spawns, so the daemon never touches the
    container. The startup preamble emits the notice from the cache this fetch
    leaves behind.
    """
    import threading

    config_service = container.resolve(IConfigService)
    index_url = resolve_index_url(config_service.get_setting("update.index_url"))
    thread = threading.Thread(
        target=background_check,
        args=(_update_cache_path(), index_url),
        daemon=True,
    )
    thread.start()


def _run_startup_preamble(  # noqa: PLR0913 - forwards the shared CLI startup options
    container: Container,
    agent: Optional[str] = None,
    setup_editor: Optional[bool] = None,
    setup_api_key: Optional[bool] = None,
    workspace_maintenance: bool = False,
    verbose_workspace: bool = False,
) -> None:
    """Run the shared startup preamble for both session entry points.

    The order is fixed so the banner layout cannot drift: workspace maintenance,
    one separator blank line, the ``Checking configurations...`` line, the cached
    update notice, then the preflight check with its drift advice. ``start``
    forwards its ``agent`` so the preflight validates the agent prompt, enables
    ``workspace_maintenance``, and sets ``verbose_workspace`` to keep the
    workspace banner and its separator blank; ``resume`` leaves the agent
    ``None`` and keeps the workspace repairs, the workspace banner, and the
    separator blank off.
    """
    config_service = container.resolve(IConfigService)
    if workspace_maintenance:
        _run_health_checks(config_service, verbose=verbose_workspace)
        _pull_workspace_on_start(config_service)
    # One separator groups the checkmark block above with the notices below.
    # It prints only when the workspace banner above is shown, so a silent
    # resume never opens with an orphan leading blank line.
    if verbose_workspace:
        typer.echo("", err=True)
    typer.echo("Checking configurations...", err=True)
    _display_update_notification(container, _update_cache_path())
    _run_cli_preflight_check(
        container,
        agent=agent,
        setup_editor=setup_editor,
        setup_api_key=setup_api_key,
    )


def _handle_startup_error(container: Container, error: Exception) -> None:
    """Print a startup error and exit with code 1 (shared by both entry points).

    A ``ConfigurationError`` additionally prints the configuration path hint.
    An ``EOFError`` is the "no terminal to answer the opening prompt" outcome
    rather than a defect, so it renders as the yellow not-started notice that
    matches the session termination notices instead of an ``Error:`` line.
    """
    from teddy_executor.core.domain.models.exceptions import ConfigurationError

    if isinstance(error, EOFError):
        typer.secho(
            "Session not started (no initial message).",
            fg=typer.colors.YELLOW,
            err=True,
        )
        raise typer.Exit(code=1)

    if isinstance(error, ConfigurationError):
        config_service = container.resolve(IConfigService)
        config_path = config_service.get_config_path()
        typer.echo(f"Error: {error}", err=True)
        typer.echo(f"Please update your configuration at: {config_path}", err=True)
    else:
        typer.echo(f"Error: {error}", err=True)
    raise typer.Exit(code=1)


def _determine_session_name(name: Optional[str], message: Optional[str]) -> str:
    """Derive the session folder fragment, slugifying the message if unnamed."""
    if name:
        return name
    if message:
        return slugify(message) or "session"
    return "session-auto"


def _emit_guard_termination(guard_reason: Optional[str]) -> None:
    """Prints a guardrail termination reason: first line red, remainder plain."""
    reason = guard_reason or "Guardrail limit reached."
    lines = reason.lstrip("\n").split("\n", 1)
    typer.secho("")
    typer.secho(lines[0], fg=typer.colors.RED)
    if len(lines) > 1:
        typer.secho(lines[1])


def _should_exit_pipeline(pipeline: bool, report: Any) -> bool:
    """True when a pipeline run's report carries a MESSAGE action to exit on.

    Short-circuits on ``not pipeline`` so a non-pipeline run never touches
    report.action_logs (mirroring the original guard order).
    """
    if not pipeline or not report.action_logs:
        return False
    return any(
        (getattr(log_entry, "action_type", None) or "").upper() == "MESSAGE"
        for log_entry in report.action_logs
    )


def _is_communication_turn(report: Any) -> bool:
    """True when the report carries a non-empty MESSAGE action.

    A communication turn means the human is present and approves the
    continuation, so the loop re-anchors the guard baseline before the limit
    check. Mirrors the orchestrator's canonical predicate: a MESSAGE action
    with non-empty details.
    """
    if not report.action_logs:
        return False
    return any(
        (getattr(log_entry, "action_type", None) or "").upper() == "MESSAGE"
        and (getattr(log_entry, "details", "") or "").strip()
        for log_entry in report.action_logs
    )


def _prompt_after_interrupt(
    container: Container,
    guard: InterruptGuard,
    pipeline: bool,
    can_continue: bool = True,
) -> Optional[str]:
    """Resolve the interrupt collaborators and run the shared interrupt flow.

    Presence and the interactor resolve here rather than at the loop's entry: a
    turn that never interrupts must not depend on ports only the interrupt path
    renders through.
    """
    from teddy_executor.adapters.inbound.cli_helpers import handle_interrupt
    from teddy_executor.core.ports.outbound.system_environment import ISystemEnvironment
    from teddy_executor.core.ports.outbound.user_interactor import IUserInteractor

    return handle_interrupt(
        guard,
        container.resolve(IUserInteractor),
        container.resolve(ISystemEnvironment),
        can_continue=can_continue,
        pipeline=pipeline,
    )


def _should_end_turn_loop(
    report: Any,
    turn_count: int,
    loop_guard: ISessionLoopGuard,
    pipeline: bool,
    require_approval: bool,
) -> bool:
    """Decide whether the turn loop ends after a completed turn.

    A communication turn shows the human is present and approves the
    continuation, so the budget baseline is re-anchored before the limit check:
    a message turn therefore never trips the limit.
    """
    cumulative_cost = float(report.metadata.get("cumulative_cost", 0.0))
    if _is_communication_turn(report):
        loop_guard.reset_baseline(turn_count, cumulative_cost)
    should_continue, guard_reason = loop_guard.should_continue(
        turn_count, cumulative_cost, require_approval
    )
    if not should_continue:
        _emit_guard_termination(guard_reason)
        return True
    # Pipeline mode: exit cleanly after the first ## Message
    return _should_exit_pipeline(pipeline, report)


def _orchestrate_session_loop(  # noqa: PLR0913
    container: Container,
    session_name: str,
    require_approval: bool,
    no_copy: bool,
    pipeline: bool = False,
    message: Optional[str] = None,
    max_turns: Optional[int] = None,
    max_cost: Optional[float] = None,
) -> None:
    """Shared turn loop for start and resume commands."""
    from teddy_executor.adapters.inbound.cli_helpers import handle_report_output
    from teddy_executor.core.ports.outbound.quit_key_listener import IQuitKeyListener

    orchestrator = container.resolve(IRunPlanUseCase)
    session_manager = container.resolve(ISessionManager)

    # The loop's own counter restarts at 1 on every run, so the turn baseline is
    # 0: a resumed run gets its full budget instead of one inflated by the turns
    # the session already spent.
    initial_turn = 0

    # The report's cumulative_cost is session-cumulative, so re-anchoring the
    # cost baseline to the session total makes the cost delta start at zero.
    initial_cost = session_manager.get_cumulative_cost(session_name)

    loop_guard = container.resolve(
        ISessionLoopGuard,
        initial_turn=initial_turn,
        initial_cost=initial_cost,
        max_turns=max_turns,
        max_cost=max_cost,
    )

    # Two-phase Ctrl+C interrupt: the container shares ONE guard instance
    # (punq.Scope.singleton — documented exception: signal disposition is
    # process-global) between this boundary and the orchestrator's
    # action-dispatch loop. The shared seam installs the handler and starts
    # the quit-key listener for the whole turn loop, then stops the listener
    # and releases the disposition on every exit path — including a raised
    # validation exit or an interrupt.
    interrupt_guard = container.resolve(InterruptGuard)
    quit_listener = container.resolve(IQuitKeyListener)

    try:
        with interrupt_scope(interrupt_guard, quit_listener):
            turn_count = 0
            while True:
                turn_count += 1
                try:
                    session_name, report = orchestrator.resume(
                        session_name=session_name,
                        require_approval=require_approval,
                        pipeline=pipeline,
                        message=message,
                    )
                except KeyboardInterrupt:
                    # The turn persisted nothing, so there is no cost to account
                    # for: an answered reply continues straight into the next
                    # instruction.
                    reply = _prompt_after_interrupt(
                        container, interrupt_guard, pipeline
                    )
                    if reply is None:
                        break
                    message = reply
                    continue
                # The injected reply is consumed by the first resume; a stale
                # message must NOT re-plan later COMPLETE_TURNs.
                message = None
                if report is None:
                    break

                # In session mode, we do NOT exit on validation failure
                # because the orchestrator triggers an automatic re-plan.
                handle_report_output(
                    container, report, no_copy, silent=True, exit_on_failure=False
                )

                # Graceful interrupt drain (Bug 58 Option B): a bare `q`/Ctrl+C
                # during action execution terminated the in-flight action and
                # skipped the rest; the turn's report.md was already persisted by
                # the orchestrator. Ask how to proceed and, when the operator
                # answers, re-enter the loop with that answer as the next
                # instruction instead of auto-advancing to a fresh turn.
                if interrupt_guard.interrupted.is_set():
                    reply = _prompt_after_interrupt(
                        container, interrupt_guard, pipeline
                    )
                    if reply is None:
                        break
                    message = reply

                if _should_end_turn_loop(
                    report, turn_count, loop_guard, pipeline, require_approval
                ):
                    break
    except KeyboardInterrupt:
        # Immediate-exit semantics (Task Brief): Ctrl+C while nothing is in
        # flight (prompts, planning) terminates the session — no report is
        # generated and nothing is mutated, so there is nothing to continue.
        _prompt_after_interrupt(
            container, interrupt_guard, pipeline, can_continue=False
        )


def _format_drift_clause(
    noun_singular: str,
    noun_plural: str,
    target_dir: str,
    edited: Sequence[str],
    missing: Sequence[str],
) -> str:
    """Builds the count-aware 'what drifted' clause for ONE notification channel.

    Distinguishes CHANGED from MISSING files and singularises on a single file,
    e.g. ``2 prompts in .teddy/prompts/ differ from this version's defaults``,
    ``1 prompt in .teddy/prompts/ is missing``, or ``3 prompts in .teddy/prompts/
    differ from this version's defaults (1 changed, 2 missing)``.
    """
    changed = len(edited)
    missing_count = len(missing)
    total = changed + missing_count
    noun = noun_singular if total == 1 else noun_plural
    if changed and missing_count:
        differ = "differs" if total == 1 else "differ"
        return (
            f"{total} {noun} in {target_dir} {differ} from this version's defaults "
            f"({changed} changed, {missing_count} missing)"
        )
    if changed:
        differ = "differs" if total == 1 else "differ"
        return f"{total} {noun} in {target_dir} {differ} from this version's defaults"
    is_are = "is" if total == 1 else "are"
    return f"{total} {noun} in {target_dir} {is_are} missing"


def _display_drift_notification(container: Container) -> list[str]:
    """Advises the restore command when user prompts/templates have drifted.

    Compares the user's ``.teddy/prompts/`` and ``docs/templates/`` against the
    bundled defaults (via ``IInitUseCase.check_drift``) and, for EACH channel that
    is BOTH enabled AND drifted, emits exactly ONE yellow, count-aware advice line
    naming the restore command. The prompts channel is emitted before the
    templates channel. Returns the list of config keys whose check actually fired
    (``checks.prompts`` / ``checks.templates``) so a shared disable-footer can
    name them. Advisory only: it runs on the preflight HEALTHY path and never
    blocks the session. Each channel is gated by its own config toggle
    (``checks.prompts`` / ``checks.templates``), both defaulting to enabled.
    """
    config = container.resolve(IConfigService)
    report = container.resolve(IInitUseCase).check_drift()
    fired: list[str] = []
    drift_lines: list[str] = []

    if config.get_setting("checks.prompts", True) and report.prompts_drifted:
        clause = _format_drift_clause(
            "prompt",
            "prompts",
            ".teddy/prompts/",
            report.edited_prompts,
            report.missing_prompts,
        )
        drift_lines.append(
            typer.style(
                f"ℹ {clause}. To update them, run: teddy init prompts",
                fg=typer.colors.YELLOW,
            )
        )
        fired.append("checks.prompts")

    if config.get_setting("checks.templates", True) and report.templates_drifted:
        clause = _format_drift_clause(
            "template",
            "templates",
            "docs/templates/",
            report.edited_templates,
            report.missing_templates,
        )
        drift_lines.append(
            typer.style(
                f"ℹ {clause}. To update them, run: teddy init templates",
                fg=typer.colors.YELLOW,
            )
        )
        fired.append("checks.templates")

    if drift_lines:
        # Stderr keeps the notices in the startup banner order even when the
        # run is redirected. The lines carry no trailing newline, so the
        # shared disable-footer (emitted next) abuts the final drift line.
        typer.echo("\n".join(drift_lines), err=True)

    return fired


def _display_update_notification(
    container: Container,
    cache_path: Path,
    *,
    current_version: str | None = None,
) -> list[str]:
    """Check the update cache and display a non-blocking notification
    if a newer version is available. Called on session startup, after
    the background check thread has been started. Gated by the
    checks.update config toggle (defaults to enabled); a disabled toggle
    suppresses the notification only -- the background fetch still runs.

    Returns ``["checks.update"]`` when a newer version is actually
    displayed, else ``[]`` so the shared disable-footer can name the
    fired check. ``current_version`` overrides the installed version so a
    caller can pin the channel branch without patching module state."""
    config = container.resolve(IConfigService)
    if not config.get_setting("checks.update", True):
        return []
    try:
        cache = read_update_cache(cache_path)
        if cache is None:
            return []
        latest = cache.get("latest_version", "")
        if not latest:
            return []
        current = current_version or get_current_version()
        if compare_versions(current, latest):
            # A pre-release install follows the pre-release channel recorded in
            # its receipt, so a bare `uv tool upgrade` would overshoot to a newer
            # dev release instead of the announced stable. `--prerelease disallow`
            # lands on the stable and preserves the recorded install source that a
            # forced reinstall discards.
            if is_prerelease(current):
                command = "uv tool upgrade teddy-cli --prerelease disallow"
            else:
                command = "uv tool upgrade teddy-cli"
            typer.echo(
                typer.style(
                    f"ℹ A new version {latest} is available. "
                    f"To upgrade, run: {command}",
                    fg=typer.colors.YELLOW,
                ),
                err=True,
            )
            return ["checks.update"]
    except Exception:
        logger.debug("Failed to display update notification", exc_info=True)
    return []


def handle_new_session(  # noqa: PLR0913
    container: Container,
    name: Optional[str],
    agent: str,
    require_approval: bool = True,
    no_copy: bool = False,
    message: Optional[str] = None,
    pipeline: bool = False,
    additional_context: Optional[list[str]] = None,
    model: Optional[str] = None,
    setup_editor: Optional[bool] = None,
    setup_api_key: Optional[bool] = None,
    mode: Optional[str] = None,
    max_turns: Optional[int] = None,
    max_cost: Optional[float] = None,
):
    """Logic for the 'start' command."""
    _start_background_update_check(container)

    try:
        # 0. An empty or whitespace-only -m means the flag was omitted: the
        # interactive opening prompt fires, and pipeline mode errors on empty.
        if message is not None and not message.strip():
            message = None

        # 0. Pipeline mode requires an initial message
        if pipeline and message is None:
            raise ValueError(
                "Pipeline mode requires an initial message via -m/--message."
            )

        # 1. Ensure project is initialized
        container.resolve(IInitUseCase).ensure_initialized()

        # 2. Shared startup preamble (workspace maintenance + preflight)
        _run_startup_preamble(
            container,
            agent=agent,
            setup_editor=setup_editor,
            setup_api_key=setup_api_key,
            workspace_maintenance=True,
            verbose_workspace=True,
        )
        _echo_config_success(container, agent, model=model)

        session_manager: ISessionManager = container.resolve(ISessionManager)
        user_interactor: IUserInteractor = container.resolve(IUserInteractor)

        # Reject a typed name before asking anything, because a name that cannot
        # become one portable path segment makes the answer unusable. The
        # truthiness test mirrors _determine_session_name, where an empty name
        # counts as absent and derives from the message instead.
        if name:
            validate_session_segment(name)

        # 2. Resolve message first if missing. Without a terminal nobody can
        # answer the opening prompt, so the run falls through to the existing
        # no-input termination instead of entering the ask loop.
        if message is None:
            system_env: ISystemEnvironment = container.resolve(ISystemEnvironment)
            if system_env.isatty():
                message = user_interactor.ask_question("What are we working on?")
            if not message:
                raise EOFError("No terminal input provided for initial message.")

        # 2. Determine session name (slugify message if name is missing)
        actual_name = _determine_session_name(name, message)
        options = SessionOptions(
            name=actual_name,
            agent_name=agent,
            initial_request=message,
            additional_context=additional_context or [],
            model=model,
            mode=mode,
        )
        session_dir = session_manager.create_session(options)
        typer.echo(f"Session created at: {session_dir}")

        # Streamlined Initialization: Trigger resume (which triggers planning for EMPTY state)
        _orchestrate_session_loop(
            container=container,
            session_name=Path(session_dir).name,
            require_approval=require_approval,
            no_copy=no_copy,
            pipeline=pipeline,
            max_turns=max_turns,
            max_cost=max_cost,
        )

    except Exception as e:
        _handle_startup_error(container, e)


def _echo_config_success(
    container: Container,
    agent: Optional[str] = None,
    model: Optional[str] = None,
) -> None:
    """Retrieves and echoes the active model and agent configuration on success.

    Args:
        container: The DI container with resolved services.
        agent: Optional agent name to display.
        model: Optional model override from CLI. If provided, this takes
               precedence over the config file value. When omitted, a configured
               ``agents.<persona>.model`` wins over ``llm.model``.
    """
    config_service = container.resolve(IConfigService)
    persona_model = None
    if agent:
        # Report the same effective model the planner resolves, so the
        # persona's configured model is visible before the first turn.
        overlay = resolve_agent_llm_overrides(
            config_service.get_setting("agents", {}), agent
        )
        persona_model = overlay.get("model")
    # One resolver owns the flag > persona > llm.model order for the banner too,
    # so the display can never drift from the model the planner uses.
    resolved_model = resolve_effective_model(
        model, persona_model, config_service.get_setting("llm.model", "unknown")
    )
    identity_lines: list[str] = []
    if agent:
        identity_lines.append(f"Agent: {canonical_agent_name(agent)}")
    identity_lines.append(f"Model: {resolved_model}")
    # A leading blank separates the identity block from whatever precedes it
    # (``Checking configurations...`` or the drift block/footer).
    typer.echo("\n" + "\n".join(identity_lines), err=True)


def _run_cli_preflight_check(
    container: Container,
    agent: Optional[str] = None,
    setup_editor: Optional[bool] = None,
    setup_api_key: Optional[bool] = None,
) -> list[str]:
    """Ensures system is configured before starting/resuming a session.

    When ``setup_editor`` is truthy, an additional editor-configuration gate
    runs on the success path so a missing or unconfigured editor is discovered
    and persisted at startup. The one-time editor setup is decoupled from the
    approval flag (Slice 00-26): every caller supplies ``setup_editor``
    explicitly, and truly headless runs (``--pipeline``/non-TTY/one-shot) pass
    ``setup_editor=False`` so they never block on a prompt.

    When ``setup_api_key`` is truthy, the resolved ``llm.api_key`` is missing,
    AND the configured model actually requires a provider key (key-requiredness
    is delegated to litellm via ``_llm_model_requires_api_key``), an interactive
    prompt persists the key to ``.teddy/.env`` BEFORE the ``ILlmClient`` is
    resolved, so the client's transient config-service instance reads the
    post-persist on-disk state (Slice 00-27). Keyless local models (e.g.
    ``lm_studio``, ``vllm``) are therefore never prompted for a dummy key. The
    gate is ADDITIVE and inert by default (``None`` -> skip), so every existing
    caller is unaffected.
    """
    from teddy_executor.core.ports.outbound.llm_client import ILlmClient
    from teddy_executor.core.domain.models.exceptions import ConfigurationError
    from teddy_executor.core.ports.outbound.prompt_manager import IPromptManager

    # API-key setup runs BEFORE the LLM client is resolved so its transient
    # config-service instance reads the freshly-persisted on-disk state. The
    # gate itself is single-sourced in ``_ensure_api_key_configured``.
    config_service = container.resolve(IConfigService)
    _ensure_api_key_configured(config_service, setup_api_key)

    llm_client = container.resolve(ILlmClient)
    # Perform local validation only to ensure fast CLI startup.
    # Remote connectivity is checked lazily by the PlanningService.
    errors = llm_client.validate_config(include_remote=False)

    if agent:
        prompt_manager = container.resolve(IPromptManager)
        if not prompt_manager.get_prompt_content(agent):
            available = prompt_manager.get_available_agents()
            agent_error = f"Agent prompt '{agent}' not found. Available agents: " + (
                ", ".join(available) if available else ""
            )
            if not errors:
                # Only an agent error -> plain ValueError (no config hint)
                raise ValueError(agent_error)
            # Prepend agent error before other errors
            errors.insert(0, agent_error)

    if not errors:
        # Editor setup runs only when the session will actually read the
        # terminal; callers pass an explicit ``setup_editor`` signal so the
        # one-time setup stays decoupled from the approval flag (Slice 00-26).
        if setup_editor:
            _validate_editor_config(container)
        return _display_drift_notification(container)

    error_msg = f"Configuration Error: {', '.join(errors)}"
    raise ConfigurationError(error_msg)


def _ensure_api_key_configured(
    config_service: IConfigService,
    setup_api_key: Optional[bool],
) -> None:
    """Runs the API-key gate when the key is missing and a key may be required.

    The gate fires only when ``setup_api_key`` is truthy and the resolved
    ``llm.api_key`` is absent or blank. A local endpoint short-circuits the
    prompt with a persisted placeholder key, because a server on the developer
    machine never needs a real credential. Otherwise the interactive prompt
    fires when the configured model actually requires a provider key
    (key-requiredness is delegated to litellm). It is ADDITIVE and inert by
    default (``setup_api_key`` of ``None``/``False`` -> skip), so callers that
    never opt in are unaffected. Single-sourced so both session entry points
    share identical gating.
    """
    if not setup_api_key or not _is_llm_api_key_missing(config_service):
        return
    if _is_local_endpoint(config_service):
        _persist_local_placeholder_key(config_service)
        return
    if _llm_model_requires_api_key(config_service):
        _prompt_for_api_key(config_service)


def _is_llm_api_key_missing(config_service: IConfigService) -> bool:
    """True when the resolved ``llm.api_key`` is absent or blank.

    A value that is not a string (e.g. ``None`` from an unresolved
    interpolation) or that is only whitespace counts as missing, mirroring the
    emptiness CHECK in ``LiteLLMAdapter.validate_config``.
    """
    api_key = config_service.get_setting("llm.api_key")
    return not (isinstance(api_key, str) and api_key.strip())


def _llm_model_requires_api_key(config_service: IConfigService) -> bool:
    """True when the configured model needs a provider API key.

    Key-requiredness is delegated to litellm (the single source of truth) so
    keyless local backends (e.g. ``lm_studio``, ``vllm``) never trigger the
    interactive key prompt. Only a missing ``*_API_KEY`` entry is a hard
    requirement; non-key entries (e.g. ``OLLAMA_API_BASE``) are advisory,
    mirroring ``LiteLLMAdapter.validate_config``. An unconfigured or
    unclassifiable model conservatively requires a key so the prompt still
    fires and the downstream model error then surfaces with its own hint.
    """
    model = config_service.get_setting("llm.model")
    if not (isinstance(model, str) and model.strip()):
        return True
    try:
        import litellm

        result = litellm.validate_environment(model=model)
    except Exception:
        import logging

        logging.getLogger(__name__).warning(
            "Could not determine the API-key requirement for model '%s'; "
            "requiring a key as a conservative fallback.",
            model,
            exc_info=True,
        )
        return True
    missing = result.get("missing_keys", []) if isinstance(result, dict) else []
    return any(str(entry).endswith("_API_KEY") for entry in missing)


def _prompt_for_api_key(config_service: IConfigService) -> None:
    """Prompts for the LLM API key and persists it to ``.teddy/.env`` (stderr).

    The key is written to ``.teddy/.env`` (never ``os.environ``) and the config
    is migrated to the ``${TEDDY_LLM_API_KEY}`` interpolation form so the
    transient ``IConfigService`` instance held by ``ILlmClient`` resolves it on
    the same run. The warning names the resolved provider and the stripped model
    so the user knows which credential to paste. An empty line skips the prompt
    with a notice, a whitespace-only entry persists nothing, and an aborted
    prompt (Ctrl-C / Ctrl-D) returns WITHOUT raising so the downstream
    validation error can surface the missing key with its own hint.
    """
    provider, model = _resolve_model_identity(config_service)
    api_base = config_service.get_setting("llm.api_base")
    remote_api_base = (
        api_base if isinstance(api_base, str) and api_base.strip() else None
    )

    typer.echo("", err=True)
    typer.secho("LLM API Key", fg=typer.colors.CYAN, bold=True, err=True)
    typer.echo("", err=True)
    warning_lines = ["\u26a0 No LLM API key configured."]
    if remote_api_base:
        warning_lines.append(f"  Endpoint: {remote_api_base}")
    elif provider:
        warning_lines.append(f"  Provider: {provider}")
    if model:
        warning_lines.append(f"  Model:    {model}")
    typer.secho("\n".join(warning_lines), fg=typer.colors.YELLOW, err=True)
    typer.echo("", err=True)

    instructions = ["Paste your key below, or press Enter on an empty line to skip."]
    if not remote_api_base:
        instructions.append(
            "To use a different provider, change llm.model in .teddy/config.yaml."
        )
    typer.secho("\n".join(instructions), fg=typer.colors.YELLOW, err=True)
    typer.echo("", err=True)

    try:
        value = typer.prompt(
            "LLM API key", hide_input=True, default="", show_default=False
        )
    except (EOFError, typer.Abort):
        return

    value = value.strip()
    if not value:
        typer.secho("\u2139 No key saved.", fg=typer.colors.YELLOW, err=True)
        return

    config_service.set_env_variable("TEDDY_LLM_API_KEY", value)
    config_service.set_setting("llm.api_key", "${TEDDY_LLM_API_KEY}")
    typer.echo("", err=True)
    typer.secho(
        "LLM API key saved to .teddy/.env.",
        fg=typer.colors.GREEN,
        err=True,
    )


def _resolve_model_identity(
    config_service: IConfigService,
) -> tuple[Optional[str], str]:
    """Resolves the provider name and the prefix-stripped model for the prompt.

    litellm is the single source of truth for provider resolution. A failed
    resolution prints the provider list to stdout, so the call runs inside a
    stdout redirect. An unresolvable model falls back to the configured string
    with no provider, so the prompt still shows which model the key belongs to.
    """
    import contextlib
    import io
    import logging

    model = config_service.get_setting("llm.model")
    if not (isinstance(model, str) and model.strip()):
        return None, ""
    api_base = config_service.get_setting("llm.api_base")
    resolved_api_base = (
        api_base if isinstance(api_base, str) and api_base.strip() else None
    )
    try:
        import litellm

        with contextlib.redirect_stdout(io.StringIO()):
            resolved_model, provider, _dynamic_key, _resolved_base = (
                litellm.get_llm_provider(model, api_base=resolved_api_base)
            )
        return str(provider), str(resolved_model)
    except Exception:
        logging.getLogger(__name__).warning(
            "Could not resolve a provider for model '%s'; showing the configured "
            "name instead.",
            model,
            exc_info=True,
        )
        return None, model.strip()


_LOCAL_PLACEHOLDER_KEY = "dummy-key-custom-endpoints"


def _is_local_endpoint(config_service: IConfigService) -> bool:
    """True when ``llm.api_base`` points at the developer machine.

    A local host means no real credential can be required, so the gate writes a
    placeholder instead of prompting. Host classification performs no DNS
    lookup, so an unresolvable name never blocks startup.
    """
    api_base = config_service.get_setting("llm.api_base")
    if not (isinstance(api_base, str) and api_base.strip()):
        return False
    return _host_is_local(_api_base_host(api_base))


def _api_base_host(api_base: str) -> Optional[str]:
    """Extracts the host from an ``api_base`` value, tolerating a missing scheme."""
    from urllib.parse import urlsplit

    value = api_base.strip()
    candidate = value if "://" in value else f"//{value}"
    try:
        return urlsplit(candidate).hostname
    except ValueError:
        return None


def _host_is_local(host: Optional[str]) -> bool:
    """True when a host names the developer machine or a private network.

    Loopback names, the ``host.docker.internal`` alias, and ``.local`` names all
    address the developer machine. Loopback, link-local, and private address
    ranges cannot be a public provider. No DNS lookup runs, so an unresolvable
    name never blocks startup.
    """
    import ipaddress

    if not host:
        return False
    normalized = host.strip("[]").casefold()
    if normalized == "localhost" or normalized.endswith(".localhost"):
        return True
    if normalized == "host.docker.internal" or normalized.endswith(".local"):
        return True
    try:
        address = ipaddress.ip_address(normalized)
    except ValueError:
        return False
    return address.is_loopback or address.is_link_local or address.is_private


def _persist_local_placeholder_key(config_service: IConfigService) -> None:
    """Writes the placeholder key for a local endpoint and prints the notice (stderr).

    The placeholder is written to ``.teddy/.env`` and the config migrates to the
    ``${TEDDY_LLM_API_KEY}`` interpolation form, mirroring the interactive
    prompt path so a server that checks the Authorization header still starts.
    """
    config_service.set_env_variable("TEDDY_LLM_API_KEY", _LOCAL_PLACEHOLDER_KEY)
    config_service.set_setting("llm.api_key", "${TEDDY_LLM_API_KEY}")
    api_base = config_service.get_setting("llm.api_base") or ""
    typer.echo("", err=True)
    typer.secho(
        f"\u2139 Local endpoint detected: {api_base}",
        fg=typer.colors.CYAN,
        err=True,
    )
    typer.secho(
        f'  Saved placeholder API key "{_LOCAL_PLACEHOLDER_KEY}" to .teddy/.env.\n'
        "  Replace TEDDY_LLM_API_KEY there if the server checks the Authorization header.",
        fg=typer.colors.YELLOW,
        err=True,
    )


def _persist_editor_choice(config_service: IConfigService, value: str) -> None:
    """Persists the editor choice and prints the green save confirmation (stderr)."""
    config_service.set_setting("editor", value)
    typer.echo("", err=True)
    typer.secho(
        "Editor preference saved to .teddy/config.yaml.",
        fg=typer.colors.GREEN,
        err=True,
    )


# Shared hint shown in BOTH editor-setup branches. It answers "my editor isn't
# here -- now what?" without the ambiguous word "listed": add it to PATH, or
# enter an absolute path (which ``which()`` resolves as a direct path even when
# the binary is off-PATH). Single-sourced so both branches stay in lockstep
# (see the editor-validation spec §4).
_EDITOR_SETUP_TIP = (
    "Tip: Don't see your editor? Make sure it's available in your PATH, "
    "or enter its absolute path below."
)


def _print_editor_setup_tip() -> None:
    """Prints the shared editor-setup hint (stderr, de-emphasised grey)."""
    typer.secho(_EDITOR_SETUP_TIP, fg=typer.colors.BRIGHT_BLACK, err=True)


def _prompt_for_editor_selection(
    config_service: IConfigService,
    helper: ConsoleToolingHelper,
    available: list[tuple[str, str]],
) -> None:
    """Prompts the user to select from the discovered editors (all on stderr).

    A valid number persists the selected editor's basename (portable across
    machines); a custom command is validated via ``which()`` and persisted
    exactly as typed; empty input persists ``"disabled"``. Out-of-range numbers
    and unavailable custom commands re-prompt.
    """
    typer.echo("", err=True)
    typer.secho("Editor Setup", fg=typer.colors.CYAN, bold=True, err=True)
    typer.echo("", err=True)
    for index, (name, _path) in enumerate(available, start=1):
        typer.echo(f"[{index}] {name}", err=True)
    typer.echo("", err=True)
    _print_editor_setup_tip()
    typer.echo("", err=True)

    prompt = (
        f"Select an editor [1-{len(available)}] "
        "(number, custom command, or empty to disable): "
    )
    while True:
        try:
            raw = typer.prompt(prompt, default="", show_default=False, err=True)
        except (EOFError, typer.Abort):
            _persist_editor_choice(config_service, "disabled")
            return
        raw = raw.strip()
        if not raw:
            _persist_editor_choice(config_service, "disabled")
            return
        if raw.isdigit():
            index = int(raw)
            if 1 <= index <= len(available):
                _persist_editor_choice(config_service, available[index - 1][0])
                return
            typer.secho(
                f"'{raw}' is not a valid selection. Choose 1-{len(available)}.",
                fg=typer.colors.RED,
                err=True,
            )
            continue
        if helper._resolve_editor_cmd(raw):
            _persist_editor_choice(config_service, raw)
            return
        typer.secho(f"'{raw}' was not found in PATH.", fg=typer.colors.RED, err=True)


def _prompt_for_custom_editor(
    config_service: IConfigService,
    helper: ConsoleToolingHelper,
) -> None:
    """Prompts for a custom editor command when discovery finds nothing (stderr).

    The command is validated via ``which()`` (never accepted without it); empty
    input persists ``"disabled"``.
    """
    typer.echo("", err=True)
    typer.secho("Editor Setup", fg=typer.colors.CYAN, bold=True, err=True)
    typer.echo("", err=True)
    _print_editor_setup_tip()
    typer.echo("", err=True)

    prompt = (
        "No known editors found. Enter a custom editor command "
        "(leave empty to disable): "
    )
    while True:
        try:
            raw = typer.prompt(prompt, default="", show_default=False, err=True)
        except (EOFError, typer.Abort):
            _persist_editor_choice(config_service, "disabled")
            return
        raw = raw.strip()
        if not raw:
            _persist_editor_choice(config_service, "disabled")
            return
        if helper._resolve_editor_cmd(raw):
            _persist_editor_choice(config_service, raw)
            return
        typer.secho(f"'{raw}' was not found in PATH.", fg=typer.colors.RED, err=True)


def _validate_editor_config(container: Container) -> None:
    """Validates editor configuration during the interactive preflight check.

    Returns early when the editor is set to the "disabled" sentinel or when a
    configured editor resolves on PATH. Otherwise emits a branch-appropriate
    warning and hands off to the discovery prompt helpers, which persist the
    user's selection to .teddy/config.yaml.
    """
    from teddy_executor.core.ports.outbound.system_environment import (
        ISystemEnvironment,
    )

    config_service = container.resolve(IConfigService)
    system_env = container.resolve(ISystemEnvironment)
    helper = ConsoleToolingHelper(system_env, config_service)

    editor_str = config_service.get_setting("editor") or ""

    # "disabled" sentinel — the user explicitly disabled the editor.
    if editor_str.strip().lower() == "disabled":
        return

    if editor_str:
        if helper.find_editor():
            return  # Configured editor resolves on PATH.
        typer.secho(
            f"\u26a0 Configured editor '{editor_str}' not found in PATH. "
            "Discovering alternatives...",
            fg=typer.colors.YELLOW,
            err=True,
        )
    else:
        typer.secho(
            "No editor configured. Please select one below:",
            fg=typer.colors.YELLOW,
            err=True,
        )

    available = helper.discover_editors()
    if available:
        _prompt_for_editor_selection(config_service, helper, available)
    else:
        _prompt_for_custom_editor(config_service, helper)


def detect_session_context() -> Optional[Dict[str, Sequence[str]]]:
    """Helper to detect the split turn manifests and the session context file."""
    cwd = Path.cwd()
    history_context = cwd / "history.context"
    resources_context = cwd / "resources.context"
    session_context = cwd.parent / "session.context"
    meta_yaml = cwd / "meta.yaml"

    if (
        history_context.exists()
        and resources_context.exists()
        and session_context.exists()
        and meta_yaml.exists()
    ):
        return {
            "History": [str(history_context)],
            "Resources": [str(resources_context)],
            "Session": [str(session_context)],
        }
    return None


def detect_session_root() -> Optional[str]:
    """Resolves the current session's root, or None outside a session.

    Derives from `detect_session_context` so the three-file session gate lives
    in one place. The scope map that function returns must not be reused as a
    path source, because `--only` and `-c` override it.
    """
    if detect_session_context() is None:
        return None
    return str(Path.cwd().parent)


def _default_context_paths(container: Container) -> list[str]:
    """Resolves the default `.teddy/*.context` entries outside a session."""
    file_system_manager = container.resolve(IFileSystemManager)
    return file_system_manager.get_context_paths()


def handle_context_gathering(
    container: Container,
    no_copy: bool,
    additional_context: Optional[Sequence[str]] = None,
    only: bool = False,
):
    """Logic for the 'context' command."""
    context_service: IGetContextUseCase = container.resolve(IGetContextUseCase)
    context_files = detect_session_context()

    if only:
        # An explicit-only run drops the default and session sets. With no -c
        # the explicit scope stays empty, so the payload carries no Resource
        # Contents section instead of falling back to the defaults.
        context_files = {"Explicit": list(additional_context or [])}
    elif additional_context:
        explicit_scope = {"Explicit": list(additional_context)}
        # Outside a session no scope map exists, so the defaults are
        # resolved here: the service globs only when the map is falsy.
        scopes = (
            dict(context_files)
            if context_files
            else {"Default": _default_context_paths(container)}
        )
        scopes.update(explicit_scope)
        context_files = scopes

    # Performance: Formatting context for Markdown doesn't use tokens, so we skip them.
    context_result = context_service.get_context(
        context_files=context_files,
        include_tokens=False,
        session_root=detect_session_root(),
    )
    formatted_context = format_project_context(context_result)
    echo_and_copy(formatted_context, no_copy=no_copy)


def _resolve_session_name(
    container: Container,
    path: Optional[str] = None,
) -> str:
    """Resolves the session name from a path or slug, CWD, or auto-detection."""
    session_manager = container.resolve(ISessionManager)
    if path:
        try:
            return session_manager.resolve_session_from_path(path)
        except ValueError:
            return session_manager.resolve_session_from_slug(path)
    try:
        return session_manager.resolve_session_from_path(str(Path.cwd().resolve()))
    except ValueError:
        return session_manager.get_latest_session_name()


def _sync_and_display_session_meta(
    container: Container,
    session_name: str,
    model: Optional[str] = None,
    agent: Optional[str] = None,
) -> None:
    """Reads latest turn meta.yaml and clears the per-turn records a new sitting re-evaluates.

    ``actual_model`` is cleared so display falls through to the current model,
    ``images_unsupported`` is cleared so a provider that gained image
    capability, or a model switched between sittings, is re-probed instead of
    staying sticky. The identity banner reflects the EFFECTIVE identity: the
    ``-a/--agent`` and ``--model`` overrides when passed, otherwise the
    session's persisted ``agent_name`` and ``model_override``.
    """
    session_manager = container.resolve(ISessionManager)
    repository: ISessionRepository = container.resolve(ISessionRepository)

    latest_turn_path = session_manager.get_latest_turn(session_name)
    meta = repository.load_meta(latest_turn_path)

    changed = False
    # Clear actual_model so display falls through to current model (override or config).
    # A removed key must count as a change so the clear reaches disk without an override.
    if "actual_model" in meta:
        meta.pop("actual_model", None)
        changed = True

    # The image-rejection record belongs to the session that recorded it, so a
    # resume drops it: a provider that gained capability, or a model switched
    # between sittings, is re-evaluated at the cost of one confirmation.
    if "images_unsupported" in meta:
        meta.pop("images_unsupported", None)
        changed = True

    # The banner mirrors what the planner resolves for the resumed turn: an
    # explicit --model flag wins, otherwise the session's persisted
    # model_override (never the stamped per-turn ``model``), then the
    # configured persona/global model.
    _echo_config_success(
        container,
        agent=agent or meta.get("agent_name"),
        model=model or meta.get("model_override"),
    )

    # Only an explicit --model writes metadata. A configuration-derived model
    # must never be stamped into the per-turn record: resolution reads
    # ``model_override`` and the persona re-resolves every turn, so a stamped
    # ``model`` would mask the persona in the telemetry display line.
    if model:
        meta["model"] = model
        meta["model_override"] = model
        changed = True
    if changed:
        repository.save_meta(f"{latest_turn_path}/meta.yaml", meta)


def handle_resume_session(  # noqa: PLR0913
    container: Container,
    path: Optional[str] = None,
    require_approval: bool = True,
    no_copy: bool = False,
    model: Optional[str] = None,
    agent: Optional[str] = None,
    message: Optional[str] = None,
    pipeline: bool = False,
    setup_editor: Optional[bool] = None,
    setup_api_key: Optional[bool] = None,
    mode: Optional[str] = None,
    max_turns: Optional[int] = None,
    max_cost: Optional[float] = None,
):
    """Logic for the 'resume' command."""
    _start_background_update_check(container)

    try:
        # 1. Shared startup preamble (preflight only; workspace repairs are start-only)
        _run_startup_preamble(
            container,
            setup_editor=setup_editor,
            setup_api_key=setup_api_key,
        )

        # 2. Resolve session name
        session_name = _resolve_session_name(container, path)

        _persist_session_mode(container, session_name, mode)

        # 3. Display actual_model and sync config overrides
        _sync_and_display_session_meta(
            container, session_name, model=model, agent=agent
        )

        # 4. Display session path (below the Agent/Model identity block).
        # `.as_posix()` keeps the banner separator-identical on every OS
        # (Windows would otherwise emit backslashes) and matches the POSIX
        # f-string that `create_session` returns for the `start` banner.
        session_relative_path = (Path(".teddy") / "sessions" / session_name).as_posix()
        typer.echo(f"Resuming session: {session_relative_path}")

        # 5. Agent switch: if -a/--agent provided, update session agent permanently.
        # A mode-only resume rewrites the session-root prompt for the existing
        # agent so it advertises the new allow-list through the same seam.
        if agent:
            container.resolve(ISessionManager).set_session_agent(session_name, agent)
        elif mode:
            session_manager = container.resolve(ISessionManager)
            latest_turn = session_manager.get_latest_turn(session_name)
            meta = container.resolve(ISessionRepository).load_meta(latest_turn)
            existing_agent = meta.get("agent_name")
            if isinstance(existing_agent, str) and existing_agent:
                session_manager.set_session_agent(session_name, existing_agent)

        # 6. Enter the session loop
        _orchestrate_session_loop(
            container=container,
            session_name=session_name,
            require_approval=require_approval,
            no_copy=no_copy,
            message=message,
            pipeline=pipeline,
            max_turns=max_turns,
            max_cost=max_cost,
        )

    except Exception as e:
        _handle_startup_error(container, e)


def _persist_session_mode(
    container: Container,
    session_name: str,
    mode: Optional[str],
) -> None:
    """Persist an explicit ``--mode`` on the latest turn metadata."""
    if not mode:
        return
    from teddy_executor.core.utils.action_modes import resolve_action_mode

    config_service = container.resolve(IConfigService)
    resolved_mode = resolve_action_mode(config_service, explicit_mode=mode)
    session_manager = container.resolve(ISessionManager)
    latest_turn = session_manager.get_latest_turn(session_name)
    repository = container.resolve(ISessionRepository)
    meta = repository.load_meta(latest_turn)
    meta["mode"] = resolved_mode.name
    repository.save_meta(f"{latest_turn}/meta.yaml", meta)
