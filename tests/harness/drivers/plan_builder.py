from textwrap import dedent
from typing import Any, Dict, List, Optional, Tuple, Union


class MarkdownPlanBuilder:
    """
    A fluent builder for creating Markdown plan strings for acceptance tests.
    Adheres to the TeDDy protocol defined in docs/project/specs/plan-format.md.
    """

    def __init__(self, title: str):
        """Initializes the builder with a plan title."""
        self._title = title
        self._agent: Optional[str] = "Developer"
        self._rationale: Optional[str] = None
        self._actions: List[Dict[str, Any]] = []
        self._message_content: Optional[str] = None

    def with_agent(self, agent: Optional[str]) -> "MarkdownPlanBuilder":
        """Sets the agent name for the plan header. Use None for no agent."""
        self._agent = agent
        return self

    def with_rationale(self, rationale: str) -> "MarkdownPlanBuilder":
        """Sets a custom rationale block."""
        self._rationale = rationale
        return self

    def _path_link(self, path: str) -> str:
        """Formats a path as a root-relative Markdown link. If already a link, returns as is."""
        if path.startswith("[") and "]" in path:
            return path
        dest = path if path.startswith("/") else f"/{path}"
        return f"[{path}]({dest})"

    @staticmethod
    def _render_flag(value: Union[bool, str]) -> str:
        """Renders a boolean flag as inline code. A caller-supplied string is
        preserved verbatim so its capitalisation reaches the parser unchanged."""
        rendered = value if isinstance(value, str) else str(value).lower()
        return f"`{rendered}`"

    @staticmethod
    def _set_flag(
        params: Dict[str, Any], key: str, value: Optional[Union[bool, str]]
    ) -> None:
        """Writes a protocol flag bullet, leaving an absent value unset."""
        if value is not None:
            params[key] = MarkdownPlanBuilder._render_flag(value)

    def add_action(
        self,
        action_type: str,
        params: Dict[str, Any],
        content_blocks: Optional[Dict[str, Tuple[str, str]]] = None,
    ):
        """Legacy generic method for adding an action block."""
        self._actions.append(
            {
                "type": action_type,
                "params": params,
                "content_blocks": content_blocks,
            }
        )
        return self

    def add_create(
        self,
        path: str,
        content: str,
        overwrite: bool = False,
        description: str = "Creating file",
    ):
        params = {"File Path": self._path_link(path), "Description": description}
        if overwrite:
            params["Overwrite"] = "true"
        return self.add_action("CREATE", params, {"": ("text", content)})

    def add_read(
        self,
        resource: str,
        description: str = "Reading resource",
        key: str = "Resource",
        allow_missing: Optional[Union[bool, str]] = None,
        allow_failure: Optional[Union[bool, str]] = None,
    ):
        params = {key: self._path_link(resource), "Description": description}
        self._set_flag(params, "Allow Missing", allow_missing)
        self._set_flag(params, "Allow Failure", allow_failure)
        return self.add_action("READ", params)

    def add_edit(
        self,
        path: str,
        find_replace: Union[str, List[Tuple[str, str]]],
        replace: Optional[str] = None,
        description: str = "Editing file",
        match_all: bool = False,
    ):
        params = {"File Path": self._path_link(path), "Description": description}
        if match_all:
            params["Match All"] = "true"

        content_blocks = {}
        if isinstance(find_replace, list):
            for i, (f, r) in enumerate(find_replace):
                # Unique keys for multiple blocks
                content_blocks[f"FIND:_{i}"] = ("text", f)
                content_blocks[f"REPLACE:_{i}"] = ("text", r)
        else:
            content_blocks = {
                "FIND:": ("text", find_replace),
                "REPLACE:": ("text", replace or ""),
            }

        return self.add_action("EDIT", params, content_blocks)

    def add_execute(self, command: str, description: str = "Running command", **kwargs):
        """
        Adds an EXECUTE action. Supports expected_outcome, allow_failure,
        background, and timeout via kwargs. Any additional kwargs are added as metadata.
        """
        params = {
            "Description": description,
            "Expected Outcome": kwargs.get("expected_outcome", "Success"),
        }

        if (allow_failure := kwargs.get("allow_failure")) is not None:
            params["Allow Failure"] = f"`{str(allow_failure).lower()}`"

        if (background := kwargs.get("background")) is not None:
            params["Background"] = f"`{str(background).lower()}`"

        if timeout := kwargs.get("timeout"):
            params["Timeout"] = str(timeout)

        # Add any other parameters (like cwd, env) directly
        for key, value in kwargs.items():
            if key not in [
                "expected_outcome",
                "allow_failure",
                "background",
                "timeout",
            ]:
                # Convert dicts (like env) to a list format for rendering
                if isinstance(value, dict):
                    rendered_list = "\n".join(
                        f"    - `{k}`: {v}" for k, v in value.items()
                    )
                    params[key] = "\n" + rendered_list
                else:
                    params[key] = str(value)

        return self.add_action("EXECUTE", params, {"": ("shell", command)})

    def add_research(self, queries: List[str], description: str = "Searching web"):
        content_blocks = {"": ("text", "\n".join(queries))}
        return self.add_action("RESEARCH", {"Description": description}, content_blocks)

    def add_move(
        self,
        source: str,
        destination: str,
        description: str = "Moving path",
        allow_missing: Optional[Union[bool, str]] = None,
        allow_failure: Optional[Union[bool, str]] = None,
    ):
        """Adds a MOVE action. Both paths render as root-relative links."""
        params = {
            "Source": self._path_link(source),
            "Destination": self._path_link(destination),
            "Description": description,
        }
        self._set_flag(params, "Allow Missing", allow_missing)
        self._set_flag(params, "Allow Failure", allow_failure)
        return self.add_action("MOVE", params)

    def add_delete(
        self,
        path: str,
        recursive: Optional[Union[bool, str]] = None,
        description: str = "Deleting path",
        allow_missing: Optional[Union[bool, str]] = None,
        allow_failure: Optional[Union[bool, str]] = None,
    ):
        """
        Adds a DELETE action. ``recursive`` is omitted when None so the parser
        default stays visible. A given value renders as the protocol flag,
        lowercased, so a raw string ``"false"`` reaches the parser as ``false``
        instead of surviving as a truthy string.
        """
        params: Dict[str, Any] = {"Path": self._path_link(path)}
        if recursive is not None:
            params["Recursive"] = f"`{str(recursive).lower()}`"
        self._set_flag(params, "Allow Missing", allow_missing)
        self._set_flag(params, "Allow Failure", allow_failure)
        params["Description"] = description
        return self.add_action("DELETE", params)

    def with_message(self, content: str) -> "MarkdownPlanBuilder":
        """Sets the plan to use a ## Message section instead of an Action Plan."""
        self._message_content = content
        return self

    def _render_params(self, params: Dict[str, Any]) -> str:
        lines = []
        params_copy = params.copy()
        for key, value in params_copy.items():
            if key in ["command", "prompt"]:
                continue
            lines.append(f"- **{key}:** {value}")
        return "\n" + "\n".join(lines) if lines else ""

    def _render_content_blocks(
        self, action_type: str, content_blocks: Optional[Dict[str, Tuple[str, str]]]
    ) -> str:
        if not content_blocks:
            return ""
        parts = []
        for key, (lang, content) in content_blocks.items():
            # Strip suffix from unique keys used for multi-edit
            display_key = key.split("_")[0] if "_" in key else key
            key_str = (
                f"#### {display_key}" if display_key and action_type == "EDIT" else ""
            )

            fence = "`````"
            if action_type in ["CREATE", "EXECUTE", "RESEARCH"]:
                fence = "````"

            block = (
                f"{key_str}\n{fence}{lang}\n{content}\n{fence}"
                if key_str
                else f"{fence}{lang}\n{content}\n{fence}"
            )
            parts.append(block)
        return "\n\n" + "\n".join(parts)

    def _build_action(self, action: Dict[str, Any]) -> str:
        action_type = action["type"].upper()
        params = action.get("params", {})
        content_blocks = action.get("content_blocks")

        action_str = f"\n### `{action_type}`"
        action_str += self._render_params(params)

        if action_type == "EXECUTE":
            command = params.get("command")
            if not command and content_blocks:
                if "COMMAND" in content_blocks:
                    command = content_blocks["COMMAND"][1]
                else:
                    command = content_blocks.get("", ("", ""))[1]

            if command:
                action_str += f"\n\n````shell\n{command}\n````"
        else:
            action_str += self._render_content_blocks(action_type, content_blocks)

        return action_str

    def build(self) -> str:
        lines = [
            f"# {self._title}",
            "- **Status:** Green 🟢",
            "- **Plan Type:** Implementation",
        ]
        if self._agent:
            lines.append(f"- **Agent:** {self._agent}")
        header = "\n".join(lines)

        if self._rationale:
            rationale_content = self._rationale
        else:
            rationale_content = dedent(
                """\
                ### Summary
                This is a test plan.

                ### Expectation
                The test should pass.

                ### Progress
                Goal: Complete the test plan.
                Reference Files: N/A

                - [ ] Phase 1

                ### Notes
                - None"""
            )

        rationale = f"## Rationale\n````text\n{rationale_content.strip()}\n````"

        if self._message_content is not None:
            message_section = f"## Message\n{self._message_content}"
            return (
                f"{header.strip()}\n\n{rationale.strip()}\n\n{message_section.strip()}"
            )

        action_plan_parts = ["## Action Plan"]
        for action in self._actions:
            action_plan_parts.append(self._build_action(action))

        return (
            f"{header.strip()}\n\n{rationale.strip()}\n\n"
            + "\n".join(action_plan_parts).strip()
        )
