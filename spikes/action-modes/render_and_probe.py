"""Render the action-modes MRP Jinja2 prototype for every bundled mode.

The script also probes whether Markdown headings inside a `## Message` body
survive a parse round-trip through `MarkdownPlanParser`.
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml
from jinja2 import Environment, FileSystemLoader, StrictUndefined

ROOT = Path(__file__).resolve().parents[2]
SPIKE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "src" / "teddy_executor" / "resources" / "config" / "config.yaml"
RENDERED_DIR = SPIKE_DIR / "rendered"

ACTION_NAMES = ("CREATE", "READ", "EDIT", "EXECUTE", "RESEARCH", "MOVE", "DELETE")
FENCE_OPEN_RE = re.compile(r"^(`{4,}|~{4,})")
HEADING_RE = re.compile(r"^#{1,6} ")
ASK_USER_SENTENCE = "Whenever something needs to be done that you cannot do directly"
ASK_USER_COMMAND_SENTENCE = "ask the user to run it and include the exact command"


def lines_outside_fences(text: str) -> list[tuple[int, str]]:
    lines = text.splitlines()
    outside: list[tuple[int, str]] = []
    fence_char: str | None = None
    fence_len = 0
    for number, line in enumerate(lines, 1):
        stripped = line.lstrip()
        if fence_char is None:
            match = FENCE_OPEN_RE.match(stripped)
            if match:
                fence_char = match.group(1)[0]
                fence_len = len(match.group(1))
                continue
            outside.append((number, line))
            continue
        if stripped.startswith(fence_char * fence_len) and set(stripped.strip()) == {
            fence_char
        }:
            fence_char = None
            fence_len = 0
    return outside


def check_rendered(mode: str, actions: list[str], rendered: str) -> list[str]:
    problems: list[str] = []
    allowed = set(actions)
    outside = lines_outside_fences(rendered)

    for action in ACTION_NAMES:
        count = sum(1 for _, line in outside if line.strip() == f"### `{action}`")
        expected = 1 if action in allowed else 0
        if count != expected:
            problems.append(
                f"{mode}: definition heading {action}: expected {expected}, found {count}"
            )

    if any(line.strip() == "## Example" for _, line in outside):
        problems.append(f"{mode}: rendered prompt contains ## Example")

    if "{Agent Name}" in rendered:
        problems.append(f"{mode}: rendered prompt keeps curly-brace agent placeholder")
    if "- **Agent:** [Agent Name]" not in rendered:
        problems.append(f"{mode}: rendered prompt missing square-bracket agent placeholder")

    if "A list of actions" in rendered:
        problems.append(f"{mode}: rendered prompt keeps 'A list of actions'")
    if allowed and "A series of actions" not in rendered:
        problems.append(f"{mode}: rendered prompt missing 'A series of actions'")
    if allowed and "omit every `(…)` annotation" not in rendered:
        problems.append(f"{mode}: Available Actions preamble missing annotation guard")

    if "derive why this response is the logical next step" in rendered:
        problems.append(f"{mode}: rendered prompt keeps the old Summary phrasing")
    if (
        "derive from first principles what the logical next steps are"
        not in rendered
    ):
        problems.append(
            f"{mode}: rendered prompt missing the first-principles Summary phrasing"
        )

    for token in ("{%", "{{", "{#"):
        if token in rendered:
            problems.append(f"{mode}: leftover Jinja token {token}")
    if "\n\n\n" in rendered:
        problems.append(f"{mode}: consecutive blank lines")

    rendered_lines = rendered.splitlines()
    exempt_headings = {f"### `{action}`" for action in ACTION_NAMES} | {
        "#### `FIND:`",
        "#### `REPLACE:`",
    }
    for number, line in outside:
        if not HEADING_RE.match(line):
            continue
        if line.strip() in exempt_headings:
            continue
        if number >= 2 and rendered_lines[number - 2] != "":
            problems.append(f"{mode}: heading on line {number} has no blank line before")
        if number < len(rendered_lines) and rendered_lines[number] != "":
            problems.append(f"{mode}: heading on line {number} has no blank line after")

    for action in ACTION_NAMES:
        if action not in allowed:
            continue
        for number, line in outside:
            if line.strip() != f"### `{action}`":
                continue
            if number >= len(rendered_lines) or not rendered_lines[number].startswith(
                "- **"
            ):
                problems.append(
                    f"{mode}: action definition {action} is not unfenced above its metadata list"
                )

    if "EDIT" in allowed:
        for label in ("#### `FIND:`", "#### `REPLACE:`"):
            for number, line in outside:
                if line.strip() != label:
                    continue
                if number >= len(rendered_lines) or not rendered_lines[
                    number
                ].startswith("~~~~"):
                    problems.append(
                        f"{mode}: {label} subheading does not sit directly above its fence"
                    )

    if allowed:
        if "## Available Actions" not in rendered:
            problems.append(f"{mode}: missing ## Available Actions")
        if "## [Action Plan | Message]" not in rendered:
            problems.append(f"{mode}: missing ## [Action Plan | Message] in structure")
    else:
        if "## Available Actions" in rendered:
            problems.append(f"{mode}: message-only prompt keeps ## Available Actions")
        if "\n## Message\n" not in rendered:
            problems.append(f"{mode}: message-only structure missing ## Message")
        if "## [Message]" in rendered:
            problems.append(f"{mode}: message-only structure keeps bracketed ## [Message]")
        if "## [Action Plan | Message]" in rendered:
            problems.append(f"{mode}: message-only structure keeps ## [Action Plan | Message]")

    if len(allowed) < 7 and ASK_USER_SENTENCE not in rendered:
        problems.append(f"{mode}: missing gated Message Protocol ask-user sentence")
    if len(allowed) == 7 and ASK_USER_SENTENCE in rendered:
        problems.append(f"{mode}: unexpected ask-user sentence with all actions allowed")

    if "EXECUTE" not in allowed and ASK_USER_COMMAND_SENTENCE not in rendered:
        problems.append(f"{mode}: missing 'ask the user to run it' command sentence")

    expected_sections = {
        "### Sequential Action Workflow": bool(allowed),
        "### Version Control": "EXECUTE" in allowed,
        "### Conflict Resolution Protocol": {"READ", "EDIT", "EXECUTE"} <= allowed,
        "### Programmatic Edits": {"EDIT", "EXECUTE"} <= allowed,
        "### Template-First Documentation": "READ" in allowed
        and bool({"CREATE", "EDIT"} & allowed),
        "### Standardized Project Tooling": bool({"CREATE", "EDIT", "EXECUTE"} & allowed),
    }
    for heading, expected_present in expected_sections.items():
        present = heading in rendered
        if present != expected_present:
            problems.append(
                f"{mode}: section {heading!r}: expected present={expected_present}, found {present}"
            )

    return problems


def probe_message_headings() -> list[str]:
    from teddy_executor.core.ports.inbound.plan_parser import InvalidPlanError
    from teddy_executor.core.services.markdown_plan_parser import MarkdownPlanParser

    parser = MarkdownPlanParser()
    variants = {
        "h3_reply_heading": "### Reply Heading\n\nBody paragraph.\n\n*TL;DR: h3.*",
        "h2_section_heading": "## Section Heading\n\nBody paragraph.\n\n*TL;DR: h2.*",
        "h1_title_heading": "# Title Heading\n\nBody paragraph under H1.",
        "mixed_heading_levels": (
            "# Top\n\nIntro.\n\n## Middle\n\nDetail.\n\n### Deep\n\nMore.\n\n"
            "#### Deeper\n\nEnd."
        ),
        "h3_action_like_heading": "### `EDIT`\n\nBody under an action-like heading.",
        "h2_action_plan_heading": "## Action Plan\n\nBody under a colliding H2 heading.",
        "h2_message_heading_repeat": "## Message\n\nBody under a repeated Message heading.",
        "h2_rationale_heading": "## Rationale\n\nBody under a repeated Rationale heading.",
        "h2_emphasized_action_plan": "## **Action Plan**\n\nBody under an emphasized H2 heading.",
        "h2_inline_code_action_plan": "## `Action Plan`\n\nBody under an inline-code H2 heading.",
    }
    results: list[str] = []
    for name, body in variants.items():
        plan_text = "\n".join(
            [
                "# Heading Survival Probe",
                "- **Agent:** Assistant",
                "- **Plan Type:** Alignment",
                "- **Status:** ON-TRACK 🟢",
                "",
                "## Rationale",
                "~" * 4,
                "### Summary",
                "Probe Markdown heading survival in a Message body.",
                "~" * 4,
                "",
                "## Message",
                "",
                body,
            ]
        )
        try:
            plan = parser.parse(plan_text)
        except InvalidPlanError as exc:
            first_line = str(exc).splitlines()[0]
            results.append(f"{name}: REJECTED: {first_line}")
            continue
        except Exception as exc:  # noqa: BLE001 - spike records every outcome
            results.append(f"{name}: ERROR {type(exc).__name__}: {exc}")
            continue

        message = plan.actions[0]
        stored = message.params.get("content", "")
        headings = [line for line in body.splitlines() if line.startswith("#")]
        survived = all(heading in stored for heading in headings)
        verbatim = stored.rstrip() == body.rstrip()
        results.append(
            f"{name}: PARSED actions={len(plan.actions)} "
            f"type={getattr(message.type, 'value', message.type)} "
            f"communicating={plan.is_communication_turn()} "
            f"headings_survived={survived} verbatim={verbatim}"
        )
        if not survived or not verbatim:
            results.append(f"    expected: {body!r}")
            results.append(f"    stored:   {stored!r}")
    return results


def probe_template_errors() -> list[str]:
    environment = Environment(
        trim_blocks=True,
        lstrip_blocks=True,
        undefined=StrictUndefined,
    )
    results: list[str] = []
    try:
        environment.from_string("{% if actions %}x{% endif %}").render()
    except Exception as exc:  # noqa: BLE001 - spike records every outcome
        results.append(f"missing_actions: {type(exc).__name__}: {exc}")
    else:
        results.append("missing_actions: NO ERROR")

    for name, source in {
        "unclosed_if": "{% if actions %}x",
        "unknown_filter": "{{ actions | no_such_filter }}",
    }.items():
        try:
            environment.from_string(source).render(actions={"READ"})
        except Exception as exc:  # noqa: BLE001 - spike records every outcome
            results.append(f"{name}: {type(exc).__name__}: {exc}")
        else:
            results.append(f"{name}: NO ERROR")
    return results


def main() -> int:
    config = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
    modes = config["modes"]
    print(f"default_mode: {config['default_mode']}")

    environment = Environment(
        loader=FileSystemLoader(SPIKE_DIR),
        trim_blocks=True,
        lstrip_blocks=True,
        keep_trailing_newline=True,
        undefined=StrictUndefined,
    )
    template = environment.get_template("MRP.md.j2")

    RENDERED_DIR.mkdir(exist_ok=True)
    all_problems: list[str] = []
    for mode, mode_config in modes.items():
        actions = list(mode_config.get("actions") or [])
        rendered = template.render(actions=set(actions))
        (RENDERED_DIR / f"{mode}.md").write_text(rendered, encoding="utf-8")
        problems = check_rendered(mode, actions, rendered)
        all_problems.extend(problems)
        print(
            f"{mode}: actions={actions} lines={len(rendered.splitlines())} "
            f"checks={'OK' if not problems else f'{len(problems)} problems'}"
        )
        for problem in problems:
            print(f"  - {problem}")

    print("\n== MarkdownPlanParser Message-body heading probe ==")
    for line in probe_message_headings():
        print(line)

    print("\n== Template error contract probe ==")
    for line in probe_template_errors():
        print(line)

    print("\nRendered files:")
    for mode in modes:
        print(f"  {RENDERED_DIR / (mode + '.md')}")
    return 1 if all_problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
