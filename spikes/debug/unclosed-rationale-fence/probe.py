"""Probe: what does the parser report when a rationale fence is never closed?"""

from __future__ import annotations

import inspect

from teddy_executor.core.ports.inbound.plan_parser import InvalidPlanError
from teddy_executor.core.services.markdown_plan_parser import MarkdownPlanParser

HEADER = (
    "# Probe Plan\n"
    "- **Agent:** Pathfinder\n"
    "- **Plan Type:** Discovery\n"
    "- **Status:** ON-TRACK \U0001f7e2\n"
)

BODY = "### Summary\nSome reasoning.\n"

READ_ACTION = "\n### `READ`\n- **Resource:** `README.md`\n- **Description:** x\n"

CASES = {
    "A_unclosed_tilde_fence": HEADER
    + "\n## Rationale\n~~~~\n"
    + BODY
    + "\n## Action Plan\n"
    + READ_ACTION,
    "B_closed_fence_no_section": HEADER + "\n## Rationale\n~~~~\n" + BODY + "~~~~\n",
    "C_unclosed_three_backticks": HEADER
    + "\n## Rationale\n```\n"
    + BODY
    + "\n## Action Plan\n"
    + READ_ACTION,
    "D_valid_control": HEADER
    + "\n## Rationale\n~~~~\n"
    + BODY
    + "~~~~\n\n## Action Plan\n"
    + READ_ACTION,
    "E_unclosed_fence_in_action": HEADER
    + "\n## Rationale\n~~~~\n"
    + BODY
    + "~~~~\n\n## Action Plan\n"
    + READ_ACTION
    + "\n~~~~\nstray text\n",
}


def show_code_fence_token() -> None:
    import mistletoe
    from mistletoe.block_token import CodeFence

    print("mistletoe", getattr(mistletoe, "__version__", "unknown"))
    print(inspect.getsource(CodeFence))


def dump_structure(parser: MarkdownPlanParser, raw: str) -> None:
    from mistletoe.block_token import Document

    clean = parser._normalize_plan_content(raw)
    doc = Document(parser._preprocessor.process(clean))
    print("  nodes:")
    for index, node in enumerate(doc.children or []):
        attrs = {}
        for key, value in vars(node).items():
            if key == "children":
                continue
            if isinstance(value, str) and len(value) > 50:
                value = value[:50] + "..."
            attrs[key] = value
        print(f"    [{index}] {type(node).__name__} {attrs}")


def main() -> None:
    show_code_fence_token()
    parser = MarkdownPlanParser()
    for name, raw in CASES.items():
        print("=" * 72)
        print(name)
        try:
            plan = parser.parse(raw)
        except InvalidPlanError as exc:
            print("  InvalidPlanError:")
            for line in str(exc).splitlines():
                print(f"    | {line}")
            offenders = [
                type(node).__name__ if node is not None else None
                for node in getattr(exc, "offending_nodes", [])
            ]
            print(f"  offending: {offenders}")
        else:
            print(
                f"  parsed OK: title={plan.title!r} actions={len(plan.actions)} "
                f"rationale={plan.rationale[:40]!r}"
            )
        dump_structure(parser, raw)


if __name__ == "__main__":
    main()
