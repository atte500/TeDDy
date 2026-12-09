"""Probe: attribute the rule's dim style, and confirm production keeps it.

``06-render-time-hr-element-probe.py`` reported its ``hr`` override as bright
green where the built-in rule is dim, and that difference was recorded as a cost
of the render-time seam. This probe attributes it by measurement instead:

1. Which style name Rich's ``HorizontalRule`` resolves, read from the
   ``get_style(...)`` call in its own source (the first version searched for a
   ``style=`` literal, which the installed element does not use, so discovery
   found nothing and reported a false failure).
2. Which style the built-in rule resolves to, and what that name maps to.
3. Whether an override reusing that same name renders identically.
4. Whether ``rule.line`` (``Rule``'s default) reproduces the bright green.
5. Whether the landed post-render collapse keeps the built-in dim style.
"""

import re
from io import StringIO
from pathlib import Path

import rich.markdown as md
from rich.console import Console
from rich.default_styles import DEFAULT_STYLES
from rich.markdown import Markdown, MarkdownElement
from rich.text import Text

from teddy_executor.core.utils.message_renderer import (
    PROSE_RENDER_WIDTH,
    render_message_body,
)

STYLE_CALL = re.compile(r"""get_style\(\s*["']([^"']+)["']""")
ANSI = re.compile(r"\x1b\[[0-9;]*m")
RULE_BODY = "Before.\n\n---\n\nAfter.\n"


def horizontal_rule_source() -> str:
    """Return the installed ``HorizontalRule`` class body."""
    text = Path(md.__file__).read_text(encoding="utf-8")
    match = re.search(
        r"^class HorizontalRule\b.*?(?=^class )", text, re.MULTILINE | re.DOTALL
    )
    return match.group(0) if match else ""


def element_class(style_name: str) -> type:
    """Return an ``hr`` element that draws ``---`` with ``style_name``."""

    class ProbeHorizontalRule(MarkdownElement):
        new_line = getattr(md.HorizontalRule, "new_line", False)

        def __rich_console__(self, console, options):
            style = console.get_style(style_name, default="none")
            yield Text("---", style=style)
            yield Text()

    return ProbeHorizontalRule


def markdown_with(style_name: str) -> type:
    """Return a ``Markdown`` whose thematic break draws with ``style_name``."""

    class ProbeMarkdown(Markdown):
        elements = {**Markdown.elements, "hr": element_class(style_name)}

    return ProbeMarkdown


def rule_styles(markdown_type) -> list[str]:
    """Return the resolved style of every emitted dash segment."""
    console = Console(
        file=StringIO(),
        width=80,
        force_terminal=False,
        color_system="standard",
        legacy_windows=False,
        _environ={},
    )
    options = console.options.update(max_width=PROSE_RENDER_WIDTH)
    lines = console.render_lines(markdown_type(RULE_BODY), options=options, pad=False)
    return [
        repr(segment.style)
        for line in lines
        for segment in line
        if segment.text and set(segment.text) == {"-"}
    ]


def production_rule_line() -> str:
    """Return the line carrying the collapsed rule from a terminal render."""
    buffer = StringIO()
    console = Console(
        file=buffer,
        width=80,
        force_terminal=True,
        color_system="standard",
        legacy_windows=False,
        _environ={},
    )
    render_message_body(RULE_BODY, console)
    return next(
        (line for line in buffer.getvalue().splitlines() if "-" in ANSI.sub("", line)),
        "",
    )


def main() -> int:
    failures: list[str] = []

    source = horizontal_rule_source()
    print("=== HorizontalRule source ===")
    print(source.strip() or "<not found>")

    discovered = STYLE_CALL.search(source)
    style_name = discovered.group(1) if discovered else ""
    print(f"discovered_style={style_name!r}")
    expected = DEFAULT_STYLES.get(style_name)
    print(f"default_style_entry={expected!r}")
    if not style_name:
        failures.append("could not discover the style name HorizontalRule resolves")
    elif expected is None or not expected.dim:
        failures.append(f"{style_name!r} is not a dim default style: {expected!r}")

    builtin = rule_styles(Markdown)
    print(f"builtin_rule_styles={builtin}")
    if builtin != ["Style(dim=True)"]:
        failures.append(f"the built-in rule is not dim: {builtin}")

    same_name = rule_styles(markdown_with(style_name)) if style_name else []
    print(f"override_reusing_{style_name}_styles={same_name}")
    if same_name != builtin:
        failures.append(f"reusing {style_name!r} did not match the built-in rule")

    rule_line_default = rule_styles(markdown_with("rule.line"))
    print(f"override_with_rule.line_styles={rule_line_default}")
    if rule_line_default == builtin:
        failures.append("'rule.line' resolved identically; attribution unresolved")

    line = production_rule_line()
    print(f"production_rule_repr={line!r}")
    plain = ANSI.sub("", line).rstrip()
    if not plain.endswith("---"):
        failures.append(f"production rule is not a 3-dash break: {plain!r}")
    if "\x1b[2m" not in line:
        failures.append("production rule lost the built-in dim style")

    if failures:
        print("FAILURES:")
        for failure in failures:
            print(f" - {failure}")
        return 1
    print("ALL ASSERTIONS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
