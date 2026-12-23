from __future__ import annotations

import logging
import os
import pathlib
import tempfile
from typing import TYPE_CHECKING, Any, Optional, cast


if TYPE_CHECKING:
    from teddy_executor.adapters.inbound.textual_plan_reviewer_app import ReviewerApp
    from teddy_executor.core.domain.models.plan import ActionData
    from teddy_executor.core.services.web_content_service import WebContentService

from teddy_executor.adapters.inbound.textual_plan_reviewer_editor import (
    _is_cli_editor,
    launch_editor,
    preview_edit_diff_viewer,
    spawn_editor,
)
from teddy_executor.core.domain.models.exceptions import WebContentFetchError
from teddy_executor.core.domain.models.project_context import ContextItem
from teddy_executor.core.utils.context_paths import is_url

logger = logging.getLogger(__name__)


async def do_preview_logic(app: ReviewerApp, node: Any, action: ActionData) -> None:
    """Internal logic for previewing/modifying complex actions."""
    if action.type == "CREATE":
        await preview_create(app, action, node)
    elif action.type == "EDIT":
        await preview_edit(app, action, node)
    elif action.type in ("EXECUTE", "RESEARCH"):
        await preview_text_action(app, action, node)
    elif action.type in ("READ", "MOVE", "DELETE"):
        await preview_readonly(app, action)


# Diff viewer orchestration moved to textual_plan_reviewer_editor.py


async def preview_edit(app: ReviewerApp, action: ActionData, node: Any) -> None:
    """Handle non-blocking preview for EDIT."""
    if not app._file_system:
        return
    path_str = cast(str, action.params.get("path", ""))
    suffix = pathlib.Path(path_str).suffix or ".txt"

    try:
        original = str(app._file_system.read_file(path_str))
    except Exception:
        original = ""
    proposed, _ = app._edit_simulator.simulate_edits(
        original, action.params.get("edits", [])
    )

    diff_viewer = app._console_tooling.get_diff_viewer_command()

    is_mock_path = (
        not isinstance(action.pending_temp_file, (str, os.PathLike))
        and action.pending_temp_file is not None
    )
    if not action.pending_temp_file or (
        not is_mock_path and not os.path.exists(action.pending_temp_file)
    ):
        action.pending_temp_file = app._system_env.create_temp_file(suffix=suffix)

    if diff_viewer and not is_mock_path:
        needs_refresh = await preview_edit_diff_viewer(
            app, action, diff_viewer, original, str(proposed)
        )
        if needs_refresh:
            app._refresh_node(node)
    else:
        final = await launch_editor(
            app,
            str(proposed),
            suffix=suffix,
            persistent_path=action.pending_temp_file,
        )
        if final is not None:
            action.modified = True
            if "edits" not in action.modified_fields:
                action.modified_fields.append("edits")
            if str(final) != str(proposed):
                action.params["edits"] = [{"find": original, "replace": str(final)}]
                action.params.pop("content", None)
            app._refresh_node(node)


async def preview_create(app: ReviewerApp, action: ActionData, node: Any) -> None:
    """Handle non-blocking preview for CREATE."""
    path_str = cast(str, action.params.get("path", ""))
    content = cast(str, action.params.get("content", ""))
    suffix = pathlib.Path(path_str).suffix or ".txt"

    # Only trigger content editor for CREATE to avoid path-input deadlock.
    # Users edit the path via the parameter list in the right pane.
    if not action.pending_temp_file:
        action.pending_temp_file = app._system_env.create_temp_file(suffix=suffix)

    new_content = await launch_editor(
        app, str(content), suffix=suffix, persistent_path=action.pending_temp_file
    )

    if new_content is not None and str(new_content) != str(content):
        action.modified = True
        if "content" not in action.modified_fields:
            action.modified_fields.append("content")
        # Content will be harvested from pending_temp_file on submit
        app._refresh_node(node)


async def preview_text_action(app: ReviewerApp, action: ActionData, node: Any) -> None:
    """Handle non-blocking preview for EXECUTE/RESEARCH."""
    key = "command" if action.type == "EXECUTE" else "queries"
    content = action.params.get(key, "")
    suffix = ".sh" if action.type == "EXECUTE" else ".txt"

    # Ensure a persistent path exists for the harvest
    if not action.pending_temp_file:
        action.pending_temp_file = app._system_env.create_temp_file(suffix=suffix)

    final = await launch_editor(
        app, str(content), suffix=suffix, persistent_path=action.pending_temp_file
    )

    if final is not None:
        action.modified = True
        if key not in action.modified_fields:
            action.modified_fields.append(key)
        if str(final) != str(content):
            action.params[key] = str(final)
        app._refresh_node(node)


def _reviewer_session_root(app: ReviewerApp) -> Optional[str]:
    """Returns the session root carried by the app's project context, if any.

    The context may be absent, and a test double may answer with a non-string
    attribute, so only a real string becomes a cache scope.
    """
    context = app.project_context
    if context is None:
        return None
    root = getattr(context, "session_root", None)
    return root if isinstance(root, str) else None


def _web_content_coordinator(app: ReviewerApp) -> Optional[WebContentService]:
    """Return the injected web content coordinator, refusing when absent.

    Every URL preview goes through the coordinator so the session cache and the
    read budget apply in one place, so an absent handle is reported instead of
    guessed at.
    """
    coordinator = getattr(app, "_web_content_service", None)
    if coordinator is None:
        app.notify("No web content service configured. Cannot fetch URL content.")
    return coordinator


def _resolve_read_resource(app: ReviewerApp, resource: str) -> Optional[dict]:
    """Resolve a READ resource: fetch URL content or validate file path.

    Returns a dict with keys 'content' (str), 'path' (str), 'is_url' (bool),
    or None on failure (error already notified).
    """
    if is_url(resource):
        coordinator = _web_content_coordinator(app)
        if coordinator is None:
            return None
        try:
            content = coordinator.fetch_one(
                resource, session_root=_reviewer_session_root(app)
            )
        except WebContentFetchError:
            app.notify(f"Failed to fetch URL: {resource}")
            return None
        if not content or not content.strip():
            app.notify(f"No content extracted from URL: {resource}")
            return None
        temp_file = tempfile.NamedTemporaryFile(
            mode="w",
            suffix=".md",
            prefix="teddy_read_url_",
            delete=False,
            encoding="utf-8",
        )
        temp_file.write(content)
        temp_path = temp_file.name
        temp_file.close()
        return {"content": content, "path": temp_path, "is_url": True}
    else:
        if not os.path.exists(resource):
            app.notify(f"Resource not found: {resource}")
            return None
        return {"content": "", "path": resource, "is_url": False}


async def preview_readonly(app: ReviewerApp, action: ActionData) -> None:
    """Handle non-blocking preview for every read-only verb.

    Opens the touched path in an external editor without harvesting content.
    A READ names its target as ``resource``, a DELETE as ``path``, and a MOVE as
    ``source``; local paths and URLs (http/https) are both supported.
    - CLI editors: subprocess.run() inside app.suspend()
    - GUI editors: Popen (background) — no ConfirmScreen (read-only, no save needed)
    - URLs: content is fetched and written to a temp file for viewing
    """
    resource = (
        action.params.get("resource")
        or action.params.get("path")
        or action.params.get("source", "")
    )
    if not resource:
        return

    # Check for editor availability
    editor_cmd = app._console_tooling.find_editor()
    if not editor_cmd:
        app.notify("No editor configured. Please configure one in .teddy/config.yaml")
        return

    editor_name = os.path.basename(editor_cmd[0])
    app.notify(f"Opening Editor: {editor_name}")

    # Resolve resource: fetch URL content via WebScraper or validate file path
    resolved = _resolve_read_resource(app, resource)
    if resolved is None:
        return

    content = resolved["content"]
    temp_path = resolved["path"]
    is_url = resolved["is_url"]

    if _is_cli_editor(editor_cmd):
        if is_url:
            logger.debug(
                "Opening READ URL (CLI editor via launch_editor): %s", resource
            )
            # launch_editor creates its own temp file, applies vim color flags, and cleans up
            await launch_editor(
                app,
                content,
                suffix=".md",
                skip_confirm=True,
            )
        else:
            logger.debug(
                "Opening READ file (CLI editor via launch_editor): %s", temp_path
            )
            # Route through launch_editor to get vim color flags, stdin flush, terminal restoration.
            # persistent_path=temp_path (the real file) — launch_editor won't modify or delete it.
            # skip_confirm=True keeps it read-only (no ConfirmScreen).
            await launch_editor(
                app,
                "",
                persistent_path=temp_path,
                skip_confirm=True,
            )
    else:
        logger.debug("Opening READ file (GUI editor): %s", temp_path)
        spawn_editor(editor_cmd, temp_path)
        # Deferred cleanup: track the temp file so it's cleaned up on TUI exit.
        # GUI editors open files asynchronously — immediate os.unlink causes empty buffer.
        if is_url:
            app._log_preview_files.append(temp_path)
    # For GUI editors, deferred cleanup via app._log_preview_files handles it.
    # No additional cleanup needed here.


async def open_context_node(app: ReviewerApp, node: Any) -> None:
    """Open the file a context node names, or the picker a System row opens.

    A target that cannot be resolved is reported rather than opened as an empty
    buffer, because a blank editor would misrepresent a file that is not there.
    A remote-URL context item is fetched through the web content coordinator and
    its body opened in a temp file, the same way a READ on a URL previews.
    """
    from teddy_executor.adapters.inbound.textual_plan_reviewer_logic import (
        is_system_row,
    )

    if is_system_row(node.data):
        _open_agent_selector(app)
        return

    if isinstance(node.data, ContextItem) and is_url(node.data.path):
        await _open_remote_context_item(app, node.data.path)
        return

    target = _context_target_path(app, node.data)
    if target is None:
        return

    await launch_editor(app, "", persistent_path=target, skip_confirm=True)


async def _open_remote_context_item(app: ReviewerApp, url: str) -> None:
    """Fetch a remote context URL through the coordinator and open its body.

    A recorded fetch failure is reported with its reason rather than opened as
    an empty buffer, and a missing coordinator refuses instead of guessing a
    handover it cannot feed.
    """
    coordinator = _web_content_coordinator(app)
    if coordinator is None:
        return
    try:
        content = coordinator.fetch_one(url, session_root=_reviewer_session_root(app))
    except WebContentFetchError as exc:
        app.notify(f"Failed to fetch context URL: {url} ({exc})")
        return
    await launch_editor(app, content, suffix=".md", skip_confirm=True)


def _resolve_session_manifest(app: ReviewerApp) -> Optional[str]:
    """Resolve the Session row to the session's own manifest file."""
    context = app.project_context
    session_root = context.session_root if context else None
    if not session_root:
        app.notify("No session in scope.")
        return None
    return _existing_path(
        app, pathlib.Path(session_root) / "session.context", "Session manifest"
    )


def _resolve_turn_file(
    app: ReviewerApp, filename: str, subject: str, unavailable_message: str
) -> Optional[str]:
    """Resolve a file inside the reviewed turn, reporting a plan that names none."""
    plan_path = app.plan.plan_path
    if not plan_path:
        app.notify(unavailable_message)
        return None
    return _existing_path(app, pathlib.Path(plan_path).parent / filename, subject)


def _resolve_persona_prompt(app: ReviewerApp, data: Any) -> Optional[str]:
    """Resolve the persona leaf to the prompt file the session holds for it."""
    from teddy_executor.core.utils.paths import match_prompt_stem

    context = app.project_context
    session_root = context.session_root if context else None
    if not session_root:
        app.notify("No session in scope.")
        return None
    agent = str(data.get("agent", "")).strip()
    if not agent:
        app.notify("The persona leaf names no agent.")
        return None
    prompt_dir = pathlib.Path(session_root)
    entries = (
        [entry for entry in prompt_dir.iterdir() if entry.is_file()]
        if prompt_dir.is_dir()
        else []
    )
    prompt_path = match_prompt_stem(entries, agent)
    if prompt_path is None:
        app.notify(f"No prompt file for {agent} in this session.")
        return None
    return _existing_path(app, prompt_path, "Persona prompt")


def _context_target_path(app: ReviewerApp, data: Any) -> Optional[str]:
    """Resolve a context node payload to the file it names, notifying on failure."""
    from teddy_executor.adapters.inbound.textual_plan_reviewer_logic import (
        HISTORY_LABEL,
        RESOURCES_LABEL,
        SESSION_LABEL,
        TURN_LABEL,
        is_persona_leaf,
    )

    if isinstance(data, ContextItem):
        return _existing_path(app, pathlib.Path(data.path), "Context file")

    if is_persona_leaf(data):
        return _resolve_persona_prompt(app, data)

    if data == SESSION_LABEL:
        return _resolve_session_manifest(app)

    turn_files = {
        TURN_LABEL: (
            "turn.context",
            "Turn manifest",
            "Turn context is unavailable for this plan.",
        ),
        HISTORY_LABEL: (
            "input.md",
            "Turn input",
            "History is unavailable for this plan.",
        ),
        RESOURCES_LABEL: (
            "resources.context",
            "Resources manifest",
            "Resources context is unavailable for this plan.",
        ),
    }
    if data in turn_files:
        filename, subject, message = turn_files[data]
        return _resolve_turn_file(app, filename, subject, message)

    return None


def _existing_path(
    app: ReviewerApp, target: pathlib.Path, subject: str
) -> Optional[str]:
    """Return the target as a POSIX path when it exists, notifying when it does not."""
    if not target.exists():
        app.notify(f"{subject} not found: {target.as_posix()}")
        return None
    return target.as_posix()


def _open_agent_selector(app: ReviewerApp) -> None:
    """Open the persona picker, reporting instead of opening when it cannot act.

    A switch needs a roster to choose from and a session to persist into, so an
    absent handle, an unscoped session, an unreadable roster, and an empty
    roster are each reported rather than rendered as a picker that cannot
    deliver a persona.
    """
    from teddy_executor.adapters.inbound.textual_plan_reviewer_widgets import (
        AgentSelectScreen,
    )
    from teddy_executor.core.domain.models.exceptions import AgentCatalogError

    catalog = getattr(app, "_agent_catalog", None)
    session_manager = getattr(app, "_session_manager", None)
    if catalog is None or session_manager is None:
        app.notify("Agent switching is unavailable in this reviewer.")
        return

    context = app.project_context
    if context is None or not context.session_root:
        app.notify("No session in scope.")
        return

    try:
        roster = catalog.list_agents()
    except AgentCatalogError as exc:
        app.notify(f"Could not list agent personas: {exc}")
        return

    if not roster:
        app.notify("No agent personas are installed.")
        return

    app.push_screen(
        AgentSelectScreen(roster, current=context.agent_name),
        callback=lambda selection: _apply_agent_selection(app, selection),
    )


def _apply_agent_selection(app: ReviewerApp, selection: Optional[str]) -> None:
    """Persist the picked persona and repaint every surface that names it.

    The switch behaves like ``resume -a``: ``set_session_agent`` records the
    persona on the session and recomposes its agent+MRP prompt, so the next turn
    is planned with the new persona while the current turn keeps the plan it
    already composed.
    """
    from textual.widgets import Tree
    from teddy_executor.adapters.inbound.textual_plan_reviewer_logic import (
        _update_detail_view,
        refresh_system_node,
    )
    from teddy_executor.core.utils.string import canonical_agent_name

    if selection is None:
        return

    context = app.project_context
    if context is None:
        return

    agent = canonical_agent_name(selection)
    session_manager = getattr(app, "_session_manager", None)
    if session_manager is not None and context.session_root:
        session_name = pathlib.Path(context.session_root).name
        session_manager.set_session_agent(session_name, agent)

    context.agent_name = agent
    context.model_name = _resolve_persona_model(app, agent)

    refresh_system_node(app)
    tree = app.query_one(Tree)
    if tree.cursor_node is not None:
        _update_detail_view(app, tree.cursor_node.data)
    app.notify(f"Switched agent to {agent}")


def _resolve_persona_model(app: ReviewerApp, agent: str) -> str:
    """Resolve the model the picked persona answers with.

    Mirrors the CLI banner's precedence — the ``--model`` flag, then the
    persona's ``agents.<persona>`` overlay, then the global ``llm.model`` — and
    reports ``Unknown`` when nothing resolves. The reviewer holds no reader for a
    recorded flag override, so a ``--model`` run keeps the flag at the provider
    while this row names the persona's model.
    """
    from teddy_executor.core.domain.models.config_schema import (
        resolve_agent_llm_overrides,
        resolve_effective_model,
    )

    model: Any = ""
    config = app.config_service
    if config is not None:
        overlay = resolve_agent_llm_overrides(config.get_setting("agents", {}), agent)
        model = resolve_effective_model(
            None, overlay.get("model"), config.get_setting("llm.model", "")
        )
    return (str(model).strip() if model else "") or "Unknown"


async def view_details_handler(app: "ReviewerApp") -> None:
    """Implementation for viewing action logs."""
    from textual.widgets import Tree
    from teddy_executor.core.domain.models.plan import ActionData
    from teddy_executor.adapters.inbound.textual_plan_reviewer_execution import (
        format_action_log,
    )

    tree = app.query_one(Tree)
    node = tree.cursor_node
    if not node or not node.data:
        return

    action = node.data
    if not isinstance(action, ActionData) or not action.executed:
        return

    if action.action_log:
        from teddy_executor.core.domain.models.config_schema import ReadConfig

        read_max_lines = ReadConfig.max_lines
        if app.config_service:
            read_max_lines = app.config_service.get_setting(
                "read.max_lines", ReadConfig.max_lines
            )
        log_content = format_action_log(action.action_log, read_max_lines)
        temp_file = app._system_env.create_temp_file(suffix=".md")
        app._log_preview_files.append(temp_file)
        await launch_editor(
            app,
            log_content,
            suffix=".md",
            persistent_path=temp_file,
            skip_confirm=True,
        )


async def view_plan_handler(app: "ReviewerApp") -> None:
    """Implementation for viewing the full plan.

    The viewer always opens the real ``plan.md`` read-only in place, so the user
    inspects exactly what will run. When the plan has no on-disk path (e.g.
    ``--plan-content``), ``launch_editor`` opens a temp copy carrying the content
    instead.
    """
    content: Optional[str] = None
    plan_path = app.plan.plan_path
    if plan_path and app._file_system:
        try:
            content = app._file_system.read_raw_file(plan_path)
        except Exception as e:
            logger.debug("Failed to read plan file for viewing: %s", e)
    if not content:
        content = app.plan.raw_content
    if not content:
        content = f"# Plan: {app.plan.title}\n\n{app.plan.rationale}\n\n"

    if not content:
        return

    # 'view' is a read-only or informational action, so we skip confirmation.
    await launch_editor(
        app,
        content,
        suffix=".md",
        persistent_path=plan_path,
        skip_confirm=True,
    )


async def add_message_handler(app: "ReviewerApp") -> None:
    """Implementation for adding user instruction message.

    Uses an external editor to compose the message, then shows a ConfirmScreen
    before storing. This defers LLM processing (harvest) until the user confirms
    or cancels, preventing the TUI freeze that occurs when content is processed
    immediately after editor exit.
    """
    # Create persistent file path if not already set
    if not hasattr(app, "_pending_message_file") or app._pending_message_file is None:
        app._pending_message_file = app._system_env.create_temp_file(suffix=".md")
        app.plan.metadata["pending_message_file"] = app._pending_message_file

    current_message = app._user_message_cache
    if current_message is None:
        current_message = app.plan.metadata.get("user_request") or ""
        if app.INSTRUCTION_MARKER not in current_message:
            current_message += app.INSTRUCTION_MARKER

    new_message = await launch_editor(
        app,
        current_message,
        suffix=".md",
        persistent_path=app._pending_message_file,
        skip_confirm=True,
    )
    if new_message is not None and new_message != current_message:
        app._user_message_cache = new_message
