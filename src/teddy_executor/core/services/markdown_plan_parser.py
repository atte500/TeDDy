from __future__ import annotations

import os
import re
from typing import TYPE_CHECKING, Any, List, Optional

if TYPE_CHECKING:
    from mistletoe.block_token import (
        Document,
    )

from teddy_executor.core.domain.models import ActionData, Plan, ActionType
from teddy_executor.core.ports.inbound.plan_parser import IPlanParser, InvalidPlanError
from teddy_executor.core.services.parser_infrastructure import (
    H1_LEVEL,
    H2_LEVEL,
    _FencePreProcessor,
    _PeekableStream,
    get_child_text,
    get_action_heading,
    consume_content_until_next_action,
    normalize_headings,
    print_ast,
)
from teddy_executor.core.services.parser_reporting import (
    format_structural_mismatch_msg,
    validate_plan_structure,
)
from teddy_executor.core.services.parser_metadata import parse_plan_metadata
from teddy_executor.core.services.action_parser_strategies import (
    parse_create_action,
    parse_delete_action,
    parse_move_action,
    parse_read_action,
)
from teddy_executor.core.services.action_parser_complex import (
    parse_edit_action,
    parse_execute_action,
    parse_research_action,
    parse_message_action,
)


class MarkdownPlanParser(IPlanParser):
    """
    A service that parses a Markdown plan string into a `Plan` domain object using a
    single-pass AST stream.
    """

    def __init__(self):
        self._preprocessor = _FencePreProcessor()
        self._valid_actions = {action.value for action in ActionType}
        self._dispatch_map = {
            "CREATE": parse_create_action,
            "READ": parse_read_action,
            "EDIT": lambda s, node=None: parse_edit_action(
                s, self._valid_actions, node=node
            ),
            "EXECUTE": parse_execute_action,
            "RESEARCH": lambda s, node=None: parse_research_action(
                s, self._valid_actions, node=node
            ),
            "MOVE": parse_move_action,
            "DELETE": parse_delete_action,
        }

    def _normalize_plan_content(self, plan_content: str) -> str:
        """Normalize raw plan text into canonical Markdown before parsing.

        Converts Windows clipboard CRLF endings to LF, trims trailing
        whitespace, strips any preamble before the first heading, and
        normalizes the H1 title.
        """
        # Normalize Windows clipboard line endings to LF so fence content and
        # extracted message sections never carry stray carriage returns.
        normalized_content = plan_content.replace("\r\n", "\n")

        # Trim trailing whitespace to prevent mistletoe from
        # interpreting trailing indentation as an unexpected code block.
        # We keep leading whitespace for potential Markdown significance (though rare at top-level).
        clean_content = normalized_content.rstrip()

        if not clean_content:
            raise InvalidPlanError("Plan content cannot be empty.")

        # Strip preamble (text before the first # heading at start of a line).
        # MULTILINE lets ^ match the start of any line, and Markdown permits up
        # to 3 leading spaces before a heading marker.
        h1_match = re.search(r"^[ \t]*#", clean_content, re.MULTILINE)
        if h1_match and h1_match.start() > 0:
            clean_content = clean_content[h1_match.start() :]

        # Normalize the H1 heading (e.g. #Title -> # Title) after preamble
        # stripping so it always targets the heading line.
        return normalize_headings(clean_content)

    @staticmethod
    def _is_session_plan(plan_path: Optional[str]) -> bool:
        """Return True when the plan path points inside a session directory."""
        if not plan_path:
            return False
        normalized_path = plan_path.replace("\\", "/").lower()
        return ".teddy/sessions/" in normalized_path

    def _write_back_session_plan(self, plan_path: str, clean_content: str) -> None:
        """Persist normalized content to a session plan file when it changed."""
        from pathlib import Path

        path_obj = Path(plan_path)
        try:
            current_disk = path_obj.read_text(encoding="utf-8")
        except Exception:
            current_disk = None
        if current_disk is not None and current_disk.rstrip() != clean_content:
            path_obj.write_text(clean_content, encoding="utf-8", newline="")

    @staticmethod
    def _truncate_plan_content(clean_content: str, first_trailing_line: int) -> str:
        """Drop the trailing paragraph run that starts at the given line."""
        # Keep the splitlines basis. Mistletoe splits the document with
        # splitlines(keepends=True), so form feeds and Unicode separators
        # already advance its line numbers.
        lines = clean_content.splitlines()
        return "\n".join(lines[: first_trailing_line - 1]).rstrip()

    def parse(self, plan_content: str, plan_path: Optional[str] = None) -> Plan:
        """
        Parses the specified Markdown plan string into a structured Plan object.
        """
        from mistletoe.block_token import (
            Document,
        )

        clean_content = self._normalize_plan_content(plan_content)

        processed_content = self._preprocessor.process(clean_content)
        doc = Document(processed_content)

        if os.environ.get("TEDDY_DEBUG"):
            print_ast(doc)

        stream = _PeekableStream(iter(doc.children or []))

        try:
            title, rationale, metadata, section_heading = self._parse_strict_top_level(
                stream, doc, clean_content
            )

            self._validate_mutual_exclusivity(doc)

            actions, trailing_line = self._parse_section_content(
                stream, clean_content, section_heading, doc
            )

            if trailing_line is not None:
                clean_content = self._truncate_plan_content(
                    clean_content, trailing_line
                )

            is_session = self._is_session_plan(plan_path)

            plan = Plan(
                title=title,
                rationale=rationale,
                actions=actions,
                metadata=metadata,
                source_doc=doc,
                is_session=is_session,
                plan_path=plan_path,
                raw_content=clean_content,
            )

            if is_session and plan_path:
                self._write_back_session_plan(plan_path, clean_content)

            return plan
        except InvalidPlanError as e:
            if "### Expected Response Structure (MRP) " in str(e):
                raise e

            # Re-format the error using the shared infrastructure to always include AST
            e_nodes = getattr(e, "offending_nodes", [])
            rich_msg = format_structural_mismatch_msg(
                doc, str(e).splitlines()[0], -1, e_nodes
            )
            raise InvalidPlanError(rich_msg, offending_nodes=e_nodes) from e

    def _raise_structural_error(
        self, doc: Document, expected_name: str, mismatch_idx: int, actual_node: Any
    ):
        """Constructs and raises a detailed structural validation error."""
        offending_nodes = [actual_node] if actual_node else []
        raise InvalidPlanError(
            self._format_structural_mismatch_msg(
                doc, expected_name, mismatch_idx, actual_node
            ),
            offending_nodes=offending_nodes,
        )

    def _format_structural_mismatch_msg(
        self, doc: Document, expected: str, mismatch_idx: int, actual_node: Any
    ) -> str:
        """Wrapper for infrastructure helper to maintain internal API for tests."""
        offending_nodes = (
            actual_node if isinstance(actual_node, list) else [actual_node]
        )
        return format_structural_mismatch_msg(
            doc, expected, mismatch_idx, offending_nodes
        )

    def _consume_mandatory_node(
        self, stream: _PeekableStream, doc: Document, idx: int, expected: str, predicate
    ) -> Any:
        node = stream.peek()
        if not node or not predicate(node):
            self._raise_structural_error(doc, expected, idx, node)
        return stream.next()

    def _parse_strict_top_level(
        self, stream: _PeekableStream, doc: Document, clean_content: str
    ) -> tuple[str, str, dict[str, str], Any]:
        from mistletoe.block_token import Heading

        # 0: Find H1 Title. Must be at index 0 per Rule 3.1.
        node = stream.peek()
        start_idx = 0

        if not node or not (isinstance(node, Heading) and node.level == H1_LEVEL):
            offending_nodes = [node] if node else []
            rich_msg = format_structural_mismatch_msg(
                doc, "a Level 1 Heading (Title)", 0, offending_nodes
            )
            raise InvalidPlanError(rich_msg, offending_nodes=offending_nodes)

        title = get_child_text(node).strip()

        self._raise_if_rationale_fence_is_unclosed(doc, clean_content)

        validate_plan_structure(doc, start_idx)

        # If we got here, the structure is correct. Consume nodes and extract data.
        stream.next()  # Title (already used)
        metadata_list_node = stream.next()
        if not metadata_list_node:
            raise InvalidPlanError(
                "Plan parsing failed: Expected metadata list missing."
            )

        metadata = parse_plan_metadata(metadata_list_node)

        stream.next()  # H2 Rationale
        rationale_node = stream.next()
        rationale = get_child_text(rationale_node).strip()
        section_heading = stream.next()  # H2 Action Plan or Message

        return title, rationale, metadata, section_heading

    def _raise_if_rationale_fence_is_unclosed(
        self, doc: "Document", clean_content: str
    ) -> None:
        """Name an unclosed `## Rationale` fence instead of the heading it swallowed.

        A fence closes at a matching delimiter or at the end of the document, and
        mistletoe records no closing state, so an unclosed rationale block is
        type-identical to a correctly closed one. Only the source text separates
        them: a closed fence leaves a line for its own closing delimiter, while an
        unclosed one runs through the last line of the plan. A fence that closes
        mid-document can still be wrong — on a delimiter meant for the block below
        it, or simply too early — which strands the plan's section heading outside
        the reach of the top-level schema.
        """
        from mistletoe.block_token import CodeFence, Heading

        children = list(doc.children or [])
        rationale_heading_idx = 2  # [002] Heading (Level 2: Rationale)
        rationale_block_idx = 3  # [003] Code Block (Rationale Content)
        if len(children) <= rationale_block_idx:
            return

        rationale_heading = children[rationale_heading_idx]
        rationale_block = children[rationale_block_idx]
        if not (
            isinstance(rationale_heading, Heading)
            and rationale_heading.level == H2_LEVEL
            and "Rationale" in get_child_text(rationale_heading)
            and isinstance(rationale_block, CodeFence)
        ):
            return

        opening_line = getattr(rationale_block, "line_number", None)
        if not opening_line:
            return
        closer_line = opening_line + 1 + len(rationale_block.content.splitlines())
        delimiter = rationale_block.delimiter

        if closer_line <= len(clean_content.splitlines()):
            self._raise_if_rationale_fence_ended_early(doc, opening_line, closer_line)
            return

        raise InvalidPlanError(
            f"The `## Rationale` code fence opened on line {opening_line} with "
            f"`{delimiter}` is never closed; add a matching `{delimiter}` line "
            "after the rationale",
            offending_nodes=[rationale_block],
        )

    def _raise_if_rationale_fence_ended_early(
        self, doc: "Document", opening_line: int, closer_line: int
    ) -> None:
        """Name a rationale fence that closed before the plan's section heading.

        A rationale ends correctly when the next top-level node is the
        `## Action Plan` or `## Message` heading. Two other arrangements still let
        the fence find a closer and look closed to the source arithmetic:

        - it closes on the delimiter meant to open the block below it, keeping
          that block's section heading inside the rationale as body text;
        - it closes before the rationale ends, leaving the rationale's own
          subsections at top level and stranding the section heading the same way.

        Only an already-broken plan reaches this check, because one carrying a real
        section heading returns at once, so a rationale that quotes an example plan
        stays valid. A closed-but-truncated plan returns earlier still, on the child
        count, so it keeps its own missing-heading diagnostic.
        """
        from mistletoe.block_token import CodeFence, Heading

        children = list(doc.children or [])
        section_heading_idx = 4  # [004] Heading (Level 2: Action Plan or Message)
        if len(children) <= section_heading_idx:
            return

        section_terms = ("Action Plan", "Message")
        if any(
            isinstance(node, Heading)
            and node.level == H2_LEVEL
            and any(term in get_child_text(node) for term in section_terms)
            for node in children
        ):
            return

        rationale_block = children[3]
        if not isinstance(rationale_block, CodeFence):
            return

        delimiter = rationale_block.delimiter
        for offset, body_line in enumerate(rationale_block.content.splitlines()):
            if not body_line.startswith("## "):
                continue
            swallowed = body_line.strip()
            if not any(term in swallowed for term in section_terms):
                continue
            heading_line = opening_line + 1 + offset
            raise InvalidPlanError(
                f"The `## Rationale` code fence opened on line {opening_line} with "
                f"`{delimiter}` runs through `{swallowed}` on line {heading_line} "
                f"and closes at line {closer_line}, which belongs to the block "
                "below it, so the plan has no section heading after the rationale; "
                f"add a matching `{delimiter}` line before `{swallowed}`",
                offending_nodes=[rationale_block],
            )

        following = children[section_heading_idx]
        if not (isinstance(following, Heading) and following.level > H2_LEVEL):
            return

        marker = "#" * following.level
        found = get_child_text(following).strip().replace("`", "")
        raise InvalidPlanError(
            f"The `## Rationale` code fence opened on line {opening_line} with "
            f"`{delimiter}` closes at line {closer_line}, and the plan continues "
            f"with `{marker} {found}` where the `## Action Plan` or `## Message` "
            "heading belongs; close the fence after the whole rationale and add "
            "the missing section heading",
            offending_nodes=[rationale_block],
        )

    def _validate_mutual_exclusivity(self, doc: "Document") -> None:
        """Validates that the document does not contain both ## Action Plan and ## Message."""
        from mistletoe.block_token import Heading

        doc_children = doc.children or []
        h2_headings = [
            n for n in doc_children if isinstance(n, Heading) and n.level == H2_LEVEL
        ]
        h2_texts = [get_child_text(h) for h in h2_headings]
        if "Action Plan" in h2_texts and "Message" in h2_texts:
            raise InvalidPlanError(
                "Plan cannot contain both '## Action Plan' and '## Message'. Mutual exclusivity is required."
            )

    def _parse_section_content(
        self,
        stream: _PeekableStream,
        clean_content: str,
        section_heading: Any,
        doc: Document,
    ) -> tuple[List[ActionData], Optional[int]]:
        """Parses the content of either a ## Message or ## Action Plan section."""
        section_name = get_child_text(section_heading).strip()
        if "Message" in section_name:
            raw_content = None
            start_line = getattr(section_heading, "line_number", None)
            if start_line is not None and start_line > 0:
                lines = clean_content.splitlines(keepends=True)
                if start_line < len(lines):
                    raw_content = "".join(lines[start_line:]).lstrip("\n")
            actions = [
                parse_message_action(
                    stream, node=section_heading, raw_content=raw_content
                )
            ]
            return actions, None
        return self._parse_actions(stream, doc)

    def _parse_actions(
        self, stream: _PeekableStream, doc: Document
    ) -> tuple[List[ActionData], Optional[int]]:
        from mistletoe.block_token import (
            BlockCode,
            CodeFence,
            Paragraph,
            ThematicBreak,
        )

        actions: List[ActionData] = []
        # 'Action Plan' heading is already consumed by _parse_strict_top_level.

        # Parse all subsequent actions
        while stream.has_next():
            node = stream.peek()
            action_heading = get_action_heading(node, self._valid_actions)

            if not action_heading:
                # Skip code blocks and thematic breaks that can appear between
                # action blocks due to formatting or trailing content.
                if isinstance(node, (BlockCode, CodeFence, ThematicBreak)):
                    stream.next()
                    continue

                # A paragraph run that reaches the document end carries no plan
                # instruction. Report where the real plan ends so the caller can
                # persist the stripped content.
                if isinstance(node, Paragraph):
                    return actions, self._trailing_run_strip_line(stream, actions, doc)

                # Accumulate offending node and raise structural error
                offending_nodes = consume_content_until_next_action(
                    stream, self._valid_actions
                )
                # A section-boundary Heading (level <= H2) is left unconsumed by
                # the helper, which then returns an empty list. Retain that
                # peeked node as the offender so the formatter can report what
                # it actually found instead of degrading to a terse headline.
                if not offending_nodes:
                    offending_nodes = [node]
                raise InvalidPlanError(
                    format_structural_mismatch_msg(
                        doc, "a Level 3 Action Heading", -1, offending_nodes
                    ),
                    offending_nodes=offending_nodes,
                )

            stream.next()  # Consume action heading
            action_type_str = get_child_text(action_heading).strip().replace("`", "")
            # Normalize: strip non-alphabetic characters so "READ**" matches "READ"
            cleaned_action_type = re.sub(r"[^A-Za-z]", "", action_type_str)

            # Guard: MESSAGE under ## Action Plan must produce a clear mutual exclusivity error
            if cleaned_action_type == "MESSAGE":
                raise InvalidPlanError(
                    "MESSAGE action is not allowed under '## Action Plan'. "
                    "Use '## Message' section instead. Mutual exclusivity is required.",
                    offending_nodes=[action_heading],
                )

            if cleaned_action_type not in self._dispatch_map:
                raise InvalidPlanError(
                    f"Unknown action type: {action_type_str}",
                    offending_nodes=[action_heading],
                )

            parse_method = self._dispatch_map[cleaned_action_type]
            actions.append(parse_method(stream, node=action_heading))

        return actions, None

    def _trailing_run_strip_line(
        self, stream: _PeekableStream, actions: List[ActionData], doc: Document
    ) -> int:
        """Return the first line of a trailing paragraph run, or raise."""
        from mistletoe.block_token import Paragraph

        trailing_run: List[Any] = [stream.next()]
        while stream.has_next() and isinstance(stream.peek(), Paragraph):
            trailing_run.append(stream.next())

        first_line = getattr(trailing_run[0], "line_number", None)
        if actions and not stream.has_next() and first_line:
            return first_line

        raise InvalidPlanError(
            format_structural_mismatch_msg(
                doc, "a Level 3 Action Heading", -1, trailing_run
            ),
            offending_nodes=trailing_run,
        )

    # Structural formatting logic moved to parser_infrastructure.py
