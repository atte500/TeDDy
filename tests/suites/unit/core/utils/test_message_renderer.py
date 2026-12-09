"""Unit tests for rendering a Message body to a console."""

import io
import re

from rich.console import Console
from rich.default_styles import DEFAULT_STYLES

from teddy_executor.core.utils.message_renderer import (
    TerminalFittedMarkdown,
    TerminalFittedTableElement,
    inline_code_theme,
    render_message_body,
)

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def _render(body: str, *, width: int = 80, terminal: bool = False) -> str:
    buffer = io.StringIO()
    console = Console(
        file=buffer,
        width=width,
        force_terminal=terminal,
        markup=False,
        highlight=False,
    )
    render_message_body(body, console)
    return buffer.getvalue()


def _plain(text: str) -> str:
    return _ANSI_RE.sub("", text)


def _longest_dash_run(text: str) -> int:
    runs = re.findall(r"-+", text)
    return max((len(run) for run in runs), default=0)


def test_prose_renders_without_markdown_markers():
    out = _plain(_render("Some **bold** prose.\n"))

    assert "bold" in out
    assert "**" not in out


def test_empty_body_renders_a_single_newline():
    assert _render("") == "\n"


def test_fence_is_separated_from_surrounding_prose_by_blank_lines():
    out = _plain(_render("Before.\n```bash\necho hi\n```\nAfter.\n"))

    assert "\n\n```bash" in out
    assert "```\n\n" in out


def test_over_long_fenced_line_stays_unbroken():
    long_line = "x" * 100

    out = _plain(_render(f"```text\n{long_line}\n```\n", width=40))

    assert long_line in out


def test_tilde_fence_keeps_its_own_delimiters():
    out = _plain(_render("~~~yaml\nkey: value\n~~~\n"))

    assert "~~~yaml" in out
    assert "```" not in out


def test_unclosed_fence_emits_no_closing_delimiter():
    out = _plain(_render("```python\nprint(1)\n"))

    assert "```python" in out
    assert out.count("```") == 1


def test_fence_delimiters_are_dim_on_a_terminal():
    out = _render("```bash\necho hi\n```\n", terminal=True)

    assert "\x1b[2m```bash" in out
    assert "echo hi" in _plain(out)
    assert "\x1b[2m```" in out


def test_inline_code_theme_drops_background_but_keeps_colour_and_weight():
    style = inline_code_theme().styles.get("markdown.code")
    default = DEFAULT_STYLES["markdown.code"]

    assert style is not None
    assert style.bgcolor is None
    assert style.color == default.color
    assert style.bold == default.bold


def test_inline_code_theme_inherits_other_markdown_styles():
    assert inline_code_theme().styles.get("markdown.strong") is not None


_WIDTH_PARAGRAPH = (
    "This paragraph is deliberately long enough to exceed a narrow console "
    "width, so a renderer that folds it at print time would leave hard "
    "newlines that no later resize could undo."
)


def test_prose_is_width_invariant_so_a_resize_can_reflow_it():
    out_wide = _plain(_render(_WIDTH_PARAGRAPH, width=80))
    out_narrow = _plain(_render(_WIDTH_PARAGRAPH, width=40))

    assert out_wide == out_narrow
    assert _WIDTH_PARAGRAPH in out_wide


_RULE_BODY = "Before.\n\n---\n\nAfter.\n"


def test_thematic_break_renders_as_three_dashes():
    for width in (40, 60, 100):
        out = _plain(_render(_RULE_BODY, width=width))

        assert _longest_dash_run(out) == 3


def test_thematic_break_collapses_even_at_a_misdetected_width():
    # A terminal that misreports its width must not lengthen the rule.
    out = _plain(_render(_RULE_BODY, width=10_000))

    assert _longest_dash_run(out) == 3


def test_thematic_break_keeps_surrounding_prose():
    out = _plain(_render(_RULE_BODY, width=60))

    assert "Before." in out
    assert "After." in out
    assert _longest_dash_run(out) == 3


def test_thematic_break_keeps_rich_dim_rule_style():
    out = _render(_RULE_BODY, width=80, terminal=True)

    rule_line = next(line for line in out.splitlines() if "---" in line)
    assert "\x1b[2m---" in rule_line


def test_blockquoted_thematic_break_keeps_its_gutter():
    out = _plain(_render("Before.\n\n> ---\n\nAfter.\n", width=80))

    rule_line = next(line for line in out.splitlines() if "-" in line)
    assert rule_line.rstrip().endswith("---")
    assert _longest_dash_run(out) == 3


def test_setext_heading_is_not_collapsed_into_a_rule():
    out = _plain(_render("Setext heading\n---\n\nBody.\n", width=60))

    assert "Setext heading" in out
    assert _longest_dash_run(out) == 0


def test_list_items_are_not_cropped_at_a_narrow_width():
    body = "- Inline `teddy resume -p` should stay whole.\n"

    out = _plain(_render(body, width=40))

    assert "Inline teddy resume -p should stay whole." in out


def test_rendered_prose_emits_no_trailing_padding():
    out = _plain(_render("Short.\n", width=80))

    assert all(line == line.rstrip() for line in out.split("\n"))


def test_prose_and_fence_are_separated_by_a_single_blank_line():
    out = _plain(_render("Before.\n```bash\necho hi\n```\nAfter.\n"))

    assert "\n\n```bash" in out
    assert "```\n\n" in out
    assert "\n\n\n" not in out


_TABLE_RULE = "\u2500"

_TABLE_BODY = (
    "| Surface | Behaviour | Owner | Notes |\n"
    "| --- | --- | --- | --- |\n"
    "| message-renderer | Lays every prose block out at the pinned width so "
    "the terminal owns the fold and reflows it on resize | core-utils | "
    "reflow invariant |\n"
    "| console-interactor | Prints the interactive ask header for a "
    "communicating turn and waits for the user reply | adapters-outbound | "
    "tty gated |\n"
)

_NESTED_TABLE_BODY = (
    f"| Surface | Behaviour |\n| --- | --- |\n| message-renderer | {'x' * 60} |\n"
)


def _lines_over_width(out: str, width: int) -> list[str]:
    return [line for line in out.split("\n") if len(line) > width]


def _rule_width(out: str) -> int:
    rules = [len(line) for line in out.split("\n") if _TABLE_RULE in line]
    assert rules, "the rendered table is missing its header rule"
    return max(rules)


def test_table_fits_within_the_terminal_width():
    for width in (40, 80, 100):
        out = _plain(_render(_TABLE_BODY, width=width))

        assert _lines_over_width(out, width) == []


def test_table_tracks_the_terminal_width_rather_than_the_prose_pin():
    rule_80 = _rule_width(_plain(_render(_TABLE_BODY, width=80)))
    rule_100 = _rule_width(_plain(_render(_TABLE_BODY, width=100)))

    assert rule_80 < rule_100
    assert rule_100 <= 100


def test_table_keeps_its_cell_text_at_a_terminal_width():
    out = _plain(_render(_TABLE_BODY, width=80))

    assert "message-renderer" in out
    assert "console-interactor" in out
    assert "core-utils" in out


def test_blockquoted_table_fits_within_the_terminal_width():
    body = "".join(f"> {line}\n" for line in _NESTED_TABLE_BODY.splitlines())

    out = _plain(_render(body, width=80))

    assert _lines_over_width(out, 80) == []


def test_listed_table_fits_within_the_terminal_width():
    body = "- item\n\n" + "".join(
        f"  {line}\n" for line in _NESTED_TABLE_BODY.splitlines()
    )

    out = _plain(_render(body, width=80))

    assert _lines_over_width(out, 80) == []


def test_long_prose_beside_a_table_stays_one_logical_line():
    body = _WIDTH_PARAGRAPH + "\n\n" + _TABLE_BODY

    wide = _plain(_render(body, width=80))
    narrow = _plain(_render(body, width=40))

    assert _WIDTH_PARAGRAPH in wide
    assert _WIDTH_PARAGRAPH in narrow


def test_table_element_is_registered_under_its_markdown_it_token():
    assert TerminalFittedMarkdown.elements["table_open"] is TerminalFittedTableElement
