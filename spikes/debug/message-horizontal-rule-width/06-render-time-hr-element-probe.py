"""Probe: draw the thematic break during Rich's render instead of patching after.

Production renders prose through Rich and then rewrites the resulting segments:
``_collapse_thematic_break`` finds a ~10,000 character rule run and replaces it
with ``---``. That patch is lossy -- by the time segments exist, the author's own
marker is unrecoverable -- so this probe tests the rendering-level seam instead:
subclass ``rich.markdown.Markdown`` and supply our own ``hr`` element, so the
break is produced by the renderer itself.

The probe reports, rather than assumes, what the installed Rich hands the
element:

1. Which attributes the element instance carries (does it get its ``hr`` token
   and therefore the authored ``markup``?).
2. The dash runs emitted for ``---``, ``-----`` and ``----------`` at narrow,
   normal, and misdetected widths, against a plain ``Markdown`` control that must
   still show the over-wide rule.
3. That a blockquoted rule keeps its gutter, a setext heading still parses as a
   heading, and long prose still stays one logical line wider than the console.

Verdict: this seam cannot carry the authored count. On Rich 15.0.0 the element is
constructed without its token (``vars(element) == []``), so ``---``, ``-----`` and
``----------`` all rendered as ``---`` (``authored_widths_preserved=False``). This
probe's own ``style="rule.line"`` literal also drew the rule bright green where
Rich's ``HorizontalRule`` resolves the dim ``markdown.hr`` style, so the colour
shift was the literal rather than the seam (see
``07-hr-style-attribution-probe.py``). Production therefore keeps the post-render
collapse in ``_collapse_thematic_break``.
"""

import importlib.metadata as metadata
import re
from io import StringIO

from rich.console import Console
from rich.markdown import Markdown, MarkdownElement
from rich.text import Text

PROSE_RENDER_WIDTH = 10_000
DEFAULT_BREAK = "---"
BOUND = 12
DASH_RUN = re.compile(r"-+")
LONG_PROSE = (
    "A single long paragraph of prose that comfortably exceeds a narrow terminal "
    "so reflow stays observable when the console is resized.\n"
)

OBSERVED: list[str] = []


class LiteralHorizontalRule(MarkdownElement):
    """Draw a thematic break during rendering, from the authored markup if given."""

    new_line = True

    def __rich_console__(self, console, options):
        markdown = getattr(self, "markdown", None)
        token = getattr(self, "token", None)
        OBSERVED.append(
            " ".join(
                (
                    f"element_attrs={sorted(vars(self))}",
                    f"token={type(token).__name__}",
                    f"markup_attr={hasattr(markdown, 'markup')}",
                    f"parsed_attr={hasattr(markdown, 'parsed')}",
                )
            )
        )
        markup = getattr(token, "markup", "") or DEFAULT_BREAK
        yield Text(markup, style="rule.line")


class LiteralRuleMarkdown(Markdown):
    """Markdown that draws its thematic breaks from their authored markup."""

    elements = {**Markdown.elements, "hr": LiteralHorizontalRule}


def render_lines(markdown_type, body, *, width=None, environ=None):
    """Render ``body`` through ``markdown_type`` and return the segment lines."""
    buffer = StringIO()
    console = Console(
        file=buffer,
        width=width,
        force_terminal=False,
        color_system=None,
        legacy_windows=False,
        _environ={} if environ is None else environ,
    )
    options = console.options.update(max_width=PROSE_RENDER_WIDTH)
    return console.render_lines(markdown_type(body), options=options, pad=False)


def plain(lines) -> str:
    """Flatten segment lines to plain text."""
    return "\n".join("".join(segment.text for segment in line) for line in lines)


def dash_runs(text: str) -> list[int]:
    """Return the length of every maximal dash run in ``text``."""
    return [len(match.group()) for match in DASH_RUN.finditer(text)]


def longest_line(text: str) -> int:
    """Return the length of the longest emitted line."""
    return max((len(line) for line in text.splitlines()), default=0)


def main() -> int:
    failures: list[str] = []
    print(f"rich={metadata.version('rich')}")
    print(f"hr_element_installed={Markdown.elements['hr'].__name__}")
    print(f"hr_element_override={LiteralRuleMarkdown.elements['hr'].__name__}")

    control_runs = dash_runs(plain(render_lines(Markdown, "----------\n", width=80)))
    print(f"control_plain_markdown_runs={control_runs}")
    if max(control_runs, default=0) < PROSE_RENDER_WIDTH:
        failures.append(f"control did not reproduce the over-wide rule: {control_runs}")

    authored: dict[str, set[int]] = {}
    for body, label in (
        ("---\n", "three"),
        ("-----\n", "five"),
        ("----------\n", "ten"),
    ):
        runs_seen: set[int] = set()
        for width in (40, 80, 10_000):
            runs = dash_runs(plain(render_lines(LiteralRuleMarkdown, body, width=width)))
            runs_seen.update(runs)
            print(f"{label}_dashes width={width} runs={runs}")
            if max(runs, default=0) > BOUND:
                failures.append(f"{label} at width {width} exceeded the bound: {runs}")
        authored[label] = runs_seen

    preserved = all(
        authored[label] == {expected}
        for label, expected in (("three", 3), ("five", 5), ("ten", 10))
    )
    print(f"authored_widths_preserved={preserved}")

    runs = dash_runs(
        plain(render_lines(LiteralRuleMarkdown, "---\n", environ={"COLUMNS": "10000"}))
    )
    print(f"three_dashes COLUMNS=10000 runs={runs}")
    if max(runs, default=0) > BOUND:
        failures.append(f"COLUMNS=10000 exceeded the bound: {runs}")

    for body in ("***\n", "___\n", "- - -\n"):
        text = plain(render_lines(LiteralRuleMarkdown, body, width=80))
        print(f"markup={body.strip()!r} rendered={text!r}")

    quoted = plain(
        render_lines(LiteralRuleMarkdown, "Before.\n\n> ---\n\nAfter.\n", width=80)
    )
    quoted_rule = next((line for line in quoted.splitlines() if "-" in line), "")
    print(f"blockquote_rule={quoted_rule!r} runs={dash_runs(quoted)}")
    if max(dash_runs(quoted), default=0) > BOUND:
        failures.append(f"blockquote exceeded the bound: {dash_runs(quoted)}")
    if not quoted_rule.rstrip().endswith("---"):
        failures.append(f"blockquote rule lost its break: {quoted_rule!r}")

    setext = plain(
        render_lines(LiteralRuleMarkdown, "Setext heading\n---\n\nBody.\n", width=60)
    )
    print(f"setext={setext!r}")
    if "Setext heading" not in setext:
        failures.append("setext heading text disappeared")
    if max(dash_runs(setext), default=0) > BOUND:
        failures.append(f"setext heading emitted a rule: {dash_runs(setext)}")

    prose = plain(render_lines(LiteralRuleMarkdown, LONG_PROSE, width=60))
    print(f"prose_longest_line={longest_line(prose)}")
    if longest_line(prose) <= 60:
        failures.append(f"prose folded to {longest_line(prose)}, reflow lost")

    print(f"element_observation={OBSERVED[0] if OBSERVED else 'never called'}")

    for label, markdown_type in (("current", Markdown), ("literal", LiteralRuleMarkdown)):
        print(f"--- {label} render of Before/rule/After ---")
        for line in render_lines(
            markdown_type, "Before.\n\n---\n\nAfter.\n", width=80
        ):
            text = "".join(segment.text for segment in line)
            if text:
                styles = sorted({repr(segment.style) for segment in line})
                print(f"  len={len(text):5} text={text[:12]!r} styles={styles}")

    if failures:
        print("FAILURES:")
        for failure in failures:
            print(f" - {failure}")
        return 1
    print("ALL ASSERTIONS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
