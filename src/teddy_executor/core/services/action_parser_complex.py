from typing import Any, Optional
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    pass

from teddy_executor.core.domain.models import ActionData, ActionType
from teddy_executor.core.ports.inbound.plan_parser import InvalidPlanError
from teddy_executor.core.services.parser_infrastructure import (
    _PeekableStream,
    get_child_text,
    get_action_heading,
    consume_content_until_next_action,
)
from teddy_executor.core.services.parser_metadata import (
    parse_action_metadata,
    parse_env_from_metadata,
)


def parse_find_replace_pair(stream: _PeekableStream) -> Optional[dict[str, Any]]:
    from mistletoe.block_token import Heading, CodeFence, BlockCode

    find_heading = stream.peek()
    if not (
        isinstance(find_heading, Heading) and "FIND:" in get_child_text(find_heading)
    ):
        return None

    stream.next()
    find_code = stream.next()
    if not isinstance(find_code, (CodeFence, BlockCode)):
        raise InvalidPlanError(
            "Missing code block for FIND in EDIT action.", offending_node=find_code
        )
    find_content = get_child_text(find_code)

    replace_heading = stream.next()
    if not (
        isinstance(replace_heading, Heading)
        and "REPLACE:" in get_child_text(replace_heading)
    ):
        raise InvalidPlanError(
            "Missing REPLACE block after FIND block",
            offending_node=replace_heading,
        )

    replace_code = stream.next()
    if not isinstance(replace_code, (CodeFence, BlockCode)):
        raise InvalidPlanError(
            "Missing REPLACE block after FIND block",
            offending_node=replace_code,
        )
    replace_content = get_child_text(replace_code)

    return {
        "find": find_content,
        "replace": replace_content,
        "find_node": find_code,
    }


def parse_edit_action(
    stream: _PeekableStream, valid_actions: set[str], node: Optional[Any] = None
) -> ActionData:
    from mistletoe.block_token import List as MdList

    metadata_list = stream.next()
    if not isinstance(metadata_list, MdList):
        raise InvalidPlanError(
            "EDIT action is missing metadata list.", offending_node=metadata_list
        )
    description, params = parse_action_metadata(
        metadata_list,
        link_key_map={"File Path": "path"},
        text_key_map={
            "Match All": "match_all",
        },
    )

    from teddy_executor.core.services.parser_infrastructure import coerce_action_params

    params = coerce_action_params(
        params,
        {
            "match_all": bool,
        },
    )

    edits = []
    while stream.has_next():
        if get_action_heading(stream.peek(), valid_actions):
            break

        pair = parse_find_replace_pair(stream)
        if pair:
            edits.append(pair)
        else:
            break

    if not edits:
        raise InvalidPlanError(
            "EDIT action found no valid FIND/REPLACE blocks.",
            offending_node=node,
        )
    params["edits"] = edits
    return ActionData(type="EDIT", description=description, params=params, node=node)


def parse_execute_action(
    stream: _PeekableStream, node: Optional[Any] = None
) -> ActionData:
    from mistletoe.block_token import List as MdList, CodeFence

    metadata_list = stream.next()
    if not isinstance(metadata_list, MdList):
        raise InvalidPlanError(
            "EXECUTE action is missing metadata list.", offending_node=metadata_list
        )

    description, params = parse_action_metadata(
        metadata_list,
        text_key_map={
            "Expected Outcome": "expected_outcome",
            "cwd": "cwd",
            "Allow Failure": "allow_failure",
            "Background": "background",
            "Timeout": "timeout",
            "Tail": "tail",
        },
    )

    if "allow_failure" in params:
        params["allow_failure"] = params["allow_failure"].lower() == "true"

    if "background" in params:
        params["background"] = params["background"].lower() == "true"

    from teddy_executor.core.services.parser_infrastructure import coerce_action_params

    params = coerce_action_params(
        params,
        {
            "timeout": int,
            "tail": int,
        },
    )

    env_from_meta = parse_env_from_metadata(metadata_list)
    if env_from_meta:
        params["env"] = env_from_meta

    command_block = stream.next()
    if not isinstance(command_block, CodeFence):
        raise InvalidPlanError(
            "EXECUTE action is missing command code block.",
            offending_node=command_block,
        )

    params["command"] = get_child_text(command_block).strip()

    return ActionData(type="EXECUTE", description=description, params=params, node=node)


def parse_research_action(
    stream: _PeekableStream, valid_actions: set[str], node: Optional[Any] = None
) -> ActionData:
    from mistletoe.block_token import List as MdList, CodeFence

    metadata_list = stream.next()
    if not isinstance(metadata_list, MdList):
        raise InvalidPlanError("RESEARCH action is missing metadata list.")

    description, _ = parse_action_metadata(metadata_list)
    content_nodes = consume_content_until_next_action(stream, valid_actions)
    queries = []
    for content_node in content_nodes:
        if isinstance(content_node, CodeFence):
            raw_content = get_child_text(content_node)
            for line in raw_content.splitlines():
                query = line.strip()
                if query:
                    queries.append(query)
    if not queries:
        raise InvalidPlanError("RESEARCH action found no query code blocks.")
    return ActionData(
        type="RESEARCH",
        description=description,
        params={"queries": queries},
        node=node,
    )


def _strip_trailing_empty_unclosed_fence(content: str) -> str:
    """Remove a trailing fence that opens a block, never closes, and holds nothing.

    A message can inherit an empty, unclosed fence from its source Markdown (a
    stray delimiter at the very end). Left in place, the renderer prints a lone
    dim delimiter. Only the empty case is removed: an unclosed fence that holds
    content stays a code block.
    """
    from teddy_executor.core.utils.markdown import (
        split_fenced_segments,
        strip_trailing_open_fence,
    )

    segments = split_fenced_segments(content)
    if not segments:
        return content
    last = segments[-1]
    if last.kind == "fence" and not last.closing and not last.content.strip():
        return strip_trailing_open_fence(content)
    return content


def parse_message_action(
    stream: _PeekableStream,
    node: Optional[Any] = None,
    raw_content: Optional[str] = None,
) -> ActionData:
    """
    Parses a MESSAGE action. If raw_content is provided (extracted directly
    from the original plan text via heading line_number), use it as-is to
    preserve blank lines and internal structure. Otherwise, fall back to
    rendering AST nodes.
    """
    content = ""
    if raw_content is not None:
        content = _strip_trailing_empty_unclosed_fence(raw_content.rstrip("\n"))
    elif stream.has_next():
        from mistletoe.markdown_renderer import MarkdownRenderer

        nodes = []
        while stream.has_next():
            nodes.append(stream.next())

        if nodes:
            with MarkdownRenderer() as renderer:
                rendered_parts = [renderer.render(node) for node in nodes]
                content = "".join(rendered_parts).strip()

    return ActionData(
        type=ActionType.MESSAGE,
        description="Message to user",
        params={"content": content},
        node=node,
    )
