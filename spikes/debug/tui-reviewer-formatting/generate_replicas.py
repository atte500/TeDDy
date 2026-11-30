"""Generate fixed replicas of the reviewer modules by anchored replacement.

Each replica is the production module with named anchors rewritten, so every
import, helper, and side effect in its body stays the real one. A hand-written
replica would have to re-invent helpers such as `get_action_summary`, which
would prove code nobody ships.

The generator refuses to write anything when an anchor does not match exactly
the expected number of times: a silent miss would prove a module that was never
changed.
"""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

ROOT = Path(__file__).resolve().parents[3]
SOURCE_DIR = ROOT / "src" / "teddy_executor" / "adapters" / "inbound"
OUTPUT_DIR = Path(__file__).resolve().parent

Patch = tuple[str, str, int]


HELPERS_PATCHES: list[Patch] = [
    (
        '    return f"  [bold]{agent_name}[/] [#888888]{tokens / 1000.0:.1f}k[/]"',
        '    return f"[bold]{agent_name}[/] [#888888]{tokens / 1000.0:.1f}k[/]"',
        1,
    ),
    (
        '        return f"  [s dim]{display_path}{status_part} {token_str}[/]"\n'
        '    return f"  [bold]{display_path}[/]{status_part} [#888888]{token_str}[/]"',
        '        return f"[s dim]{display_path}{status_part} {token_str}[/]"\n'
        '    return f"[bold]{display_path}[/]{status_part} [#888888]{token_str}[/]"',
        1,
    ),
    ("{type_str}: {summary}", "{type_str} \u2013 {summary}", 3),
    (
        '    """Extract context-specific detail population logic."""\n'
        "    from teddy_executor.adapters.inbound.textual_plan_reviewer_widgets"
        " import DetailItem",
        '    """Extract context-specific detail population logic."""\n'
        "    from teddy_executor.adapters.inbound.textual_plan_reviewer_logic import (\n"
        "        CONTEXT_ROOT,\n"
        "        HISTORY_LABEL,\n"
        "        SESSION_LABEL,\n"
        "        SYSTEM_LABEL,\n"
        "        TURN_LABEL,\n"
        "    )\n"
        "    from teddy_executor.adapters.inbound.textual_plan_reviewer_widgets"
        " import DetailItem",
        1,
    ),
    ('                "Total Context",', '                "Context",', 1),
    (
        "        pane.append(\n"
        "            DetailItem(\n"
        '                "\u2022 System",\n'
        '                f"{(app.project_context.system_prompt_tokens +'
        ' system_info_tokens) / 1000.0:.1f}k",\n'
        "            )\n"
        "        )",
        "        system_tokens = (\n"
        "            app.project_context.system_prompt_tokens + system_info_tokens\n"
        "        )",
        1,
    ),
    (
        '        pane.append(DetailItem("\u2022 Session", f"{session_tokens / 1000.0:.1f}k"))\n'
        '        pane.append(DetailItem("\u2022 Turn", f"{turn_tokens / 1000.0:.1f}k"))\n'
        '        pane.append(DetailItem("\u2022 History", f"{history_tokens / 1000.0:.1f}k"))\n'
        "\n"
        "        model_name, provider = split_model_identity("
        "app.project_context.model_name)\n"
        '        pane.append(DetailItem("Model", model_name))\n'
        '        pane.append(DetailItem("Provider", provider))\n'
        "        pane.append(\n"
        "            DetailItem(\n"
        '                "Session Cost", format_cost_usd(app.project_context.session_cost)\n'
        "            )\n"
        "        )",
        "        if data == CONTEXT_ROOT:\n"
        "            model_name, provider = split_model_identity(\n"
        "                app.project_context.model_name\n"
        "            )\n"
        "            model_label = (\n"
        '                model_name if provider == "unknown" else f"{provider}/{model_name}"\n'
        "            )\n"
        "            prompt_tokens, cached_tokens = _session_usage(app)\n"
        '            pane.append(DetailItem("Model", model_label))\n'
        "            pane.append(\n"
        "                DetailItem(\n"
        '                    "Session Cost",\n'
        "                    format_cost_usd(app.project_context.session_cost)\n"
        "                    + format_cached_share(\n"
        "                        app.project_context.session_cost,\n"
        "                        prompt_tokens,\n"
        "                        cached_tokens,\n"
        "                    ),\n"
        "                )\n"
        "            )\n"
        "            return\n"
        "\n"
        "        if data not in (SYSTEM_LABEL, SESSION_LABEL, TURN_LABEL, HISTORY_LABEL):\n"
        "            return\n"
        '        pane.append(DetailItem("\u2022 System", f"{system_tokens / 1000.0:.1f}k"))\n'
        '        pane.append(DetailItem("\u2022 Session", f"{session_tokens / 1000.0:.1f}k"))\n'
        '        pane.append(DetailItem("\u2022 Turn", f"{turn_tokens / 1000.0:.1f}k"))\n'
        '        pane.append(DetailItem("\u2022 History", f"{history_tokens / 1000.0:.1f}k"))\n',
        1,
    ),
]


LOGIC_PATCHES: list[Patch] = [
    (
        "def is_system_node(data: Any) -> bool:\n"
        '    """Whether a payload is the System row or the persona leaf beneath it."""\n'
        "    return data == SYSTEM_LABEL or is_persona_leaf(data)",
        "def is_system_node(data: Any) -> bool:\n"
        '    """Whether a payload is the System row or the persona leaf beneath it."""\n'
        "    return data == SYSTEM_LABEL or is_persona_leaf(data)\n"
        "\n"
        "\n"
        "def is_system_row(data: Any) -> bool:\n"
        '    """Whether a payload is the System row itself, not the picker leaf."""\n'
        "    return data == SYSTEM_LABEL",
        1,
    ),
    (
        "    if node.data in (SESSION_LABEL, TURN_LABEL) or is_system_node(node.data):\n"
        "        # A scope header opens its own manifest and the System row opens the\n"
        "        # persona picker; neither accepts another action.\n"
        '        return action_name == "edit_details"',
        "    if node.data in (SESSION_LABEL, TURN_LABEL, HISTORY_LABEL) or is_system_row(\n"
        "        node.data\n"
        "    ):\n"
        "        # A scope header opens its own manifest and the System row opens the\n"
        "        # persona picker; neither accepts another action.\n"
        '        return action_name == "edit_details"\n'
        "\n"
        "    if is_persona_leaf(node.data):\n"
        "        # The persona leaf opens its own session prompt file instead of the\n"
        "        # picker its parent row opens.\n"
        '        return action_name == "edit_details"',
        1,
    ),
]


PREVIEWS_PATCHES: list[Patch] = [
    (
        "    from teddy_executor.adapters.inbound.textual_plan_reviewer_logic import (\n"
        "        is_system_node,\n"
        "    )\n"
        "\n"
        "    if is_system_node(node.data):",
        "    from teddy_executor.adapters.inbound.textual_plan_reviewer_logic import (\n"
        "        is_system_row,\n"
        "    )\n"
        "\n"
        "    if is_system_row(node.data):",
        1,
    ),
    (
        "    from teddy_executor.adapters.inbound.textual_plan_reviewer_logic import (\n"
        "        SESSION_LABEL,\n"
        "        TURN_LABEL,\n"
        "    )",
        "    from teddy_executor.adapters.inbound.textual_plan_reviewer_logic import (\n"
        "        HISTORY_LABEL,\n"
        "        SESSION_LABEL,\n"
        "        TURN_LABEL,\n"
        "        is_persona_leaf,\n"
        "    )",
        1,
    ),
    (
        "        return _existing_path(\n"
        '            app, pathlib.Path(plan_path).parent / "turn.context", "Turn manifest"\n'
        "        )\n"
        "\n"
        "    return None",
        "        return _existing_path(\n"
        '            app, pathlib.Path(plan_path).parent / "turn.context", "Turn manifest"\n'
        "        )\n"
        "\n"
        "    if data == HISTORY_LABEL:\n"
        "        plan_path = app.plan.plan_path\n"
        "        if not plan_path:\n"
        '            app.notify("History is unavailable for this plan.")\n'
        "            return None\n"
        "        return _existing_path(\n"
        '            app, pathlib.Path(plan_path).parent / "input.md", "Turn input"\n'
        "        )\n"
        "\n"
        "    if is_persona_leaf(data):\n"
        "        session_root = (\n"
        "            app.project_context.session_root if app.project_context else None\n"
        "        )\n"
        "        if not session_root:\n"
        '            app.notify("No session in scope.")\n'
        "            return None\n"
        '        agent = str(data.get("agent", "")).strip()\n'
        "        if not agent:\n"
        '            app.notify("The persona leaf names no agent.")\n'
        "            return None\n"
        "        prompt_path = _persona_prompt_path(\n"
        "            pathlib.Path(session_root), agent\n"
        "        )\n"
        "        if prompt_path is None:\n"
        '            app.notify(f"No prompt file for {agent} in this session.")\n'
        "            return None\n"
        '        return _existing_path(app, prompt_path, "Persona prompt")\n'
        "\n"
        "    return None",
        1,
    ),
]


HELPERS_TAIL = '''

def format_cached_share(
    session_cost: Any, prompt_tokens: int, cached_tokens: int
) -> str:
    """Render the provider's cache share exactly as the console telemetry does.

    The console answers this question with the recorded cost and the session's
    cumulative token pair, and the panel must not answer it differently, so the
    guard and the rounding live in one function both surfaces call.
    """
    if session_cost is None or session_cost <= 0:
        return ""
    if prompt_tokens <= 0 or cached_tokens <= 0:
        return ""
    pct = min(100, round(cached_tokens * 100 / prompt_tokens))
    return f" ({pct}% cached)"


def _session_usage(app: Any) -> tuple[int, int]:
    """Read the session's cumulative prompt/cached pair from turn metadata."""
    import pathlib

    manager = getattr(app, "_session_manager", None)
    plan_path = getattr(getattr(app, "plan", None), "plan_path", None)
    if manager is None or not plan_path:
        return 0, 0
    meta = manager.load_turn_meta(str(pathlib.Path(plan_path).parent))
    prompt_tokens = int(meta.get("cumulative_prompt_tokens") or 0)
    cached_tokens = int(meta.get("cumulative_cached_tokens") or 0)
    return prompt_tokens, cached_tokens
'''


PREVIEWS_TAIL = '''

def _persona_prompt_path(prompt_dir: "pathlib.Path", agent: str) -> "pathlib.Path | None":
    """Find the session's prompt file for an agent by its casefolded stem.

    The session writes one prompt file per agent and its own resolver compares
    the stem casefolded, so the leaf must resolve the file that is there rather
    than a guessed capitalization: a case-insensitive filesystem would answer
    ``exists()`` for the wrong guess and hide the difference. A Markdown file
    wins when a stale sibling shares the stem.
    """
    from teddy_executor.core.utils.paths import prefer_markdown

    if not prompt_dir.is_dir():
        return None
    wanted = agent.casefold()
    matches = [
        entry
        for entry in prompt_dir.iterdir()
        if entry.is_file() and entry.stem.casefold() == wanted
    ]
    return prefer_markdown(matches)
'''


def apply_patches(source: str, patches: Sequence[Patch], module: str) -> str:
    """Rewrite every anchor, refusing to continue on an unexpected match count."""
    for anchor, replacement, expected in patches:
        found = source.count(anchor)
        if found != expected:
            raise SystemExit(
                f"{module}: anchor matched {found} time(s), expected {expected}:\n"
                f"{anchor}"
            )
        source = source.replace(anchor, replacement)
    return source


def write_replica(source_name: str, patches: Sequence[Patch], tail: str = "") -> None:
    """Write one replica beside this generator."""
    source = (SOURCE_DIR / source_name).read_text(encoding="utf-8")
    patched = apply_patches(source, patches, source_name) + tail
    target = OUTPUT_DIR / f"replica_{source_name}"
    target.write_text(patched, encoding="utf-8")
    print(f"wrote {target.name} ({len(patches)} anchors)")


def main() -> None:
    write_replica("textual_plan_reviewer_helpers.py", HELPERS_PATCHES, HELPERS_TAIL)
    write_replica("textual_plan_reviewer_logic.py", LOGIC_PATCHES)
    write_replica("textual_plan_reviewer_previews.py", PREVIEWS_PATCHES, PREVIEWS_TAIL)


if __name__ == "__main__":
    main()
