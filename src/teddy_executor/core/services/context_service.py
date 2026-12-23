import concurrent.futures
from enum import Enum
from typing import Dict, List, Mapping, Optional, Sequence
from teddy_executor.core.domain.models import (
    CachedWebContent,
    ContextItem,
    ImageAttachment,
    ProjectContext,
)
from teddy_executor.core.utils.context_paths import is_url, resolve_context_entries
from teddy_executor.core.utils.markdown import (
    embed_in_fence,
    get_language_from_path,
    is_own_session_path,
    is_session_history_path,
    get_session_history_display_name,
    get_session_history_sort_key,
)
from teddy_executor.core.ports.inbound.get_context_use_case import IGetContextUseCase
from teddy_executor.core.ports.outbound.file_system_manager import IFileSystemManager
from teddy_executor.core.ports.outbound.repo_tree_generator import IRepoTreeGenerator
from teddy_executor.core.ports.outbound.environment_inspector import (
    IEnvironmentInspector,
)
from teddy_executor.core.ports.outbound.llm_client import ILlmClient
from teddy_executor.core.ports.outbound.config_service import IConfigService
from teddy_executor.core.ports.outbound.pdf_extractor import IPdfExtractor
from teddy_executor.core.services.web_content_service import WebContentService
from teddy_executor.core.domain.models.config_schema import DEFAULT_APP_CONFIG
from teddy_executor.core.utils.pdf import cap_extracted_text, is_pdf_source
from teddy_executor.core.utils.image_tokens import estimate_image_tokens
from teddy_executor.core.utils.images import (
    build_image_attachment,
    image_reference_line,
    is_image_source,
)
from teddy_executor.core.utils.string import truncate_lines


class PayloadSection(Enum):
    """The ordered sections of a session payload's body.

    The order is load-bearing for provider prefix caching, so it lives in one
    place: a future section is inserted here with a renderer, never spliced into
    a call site.
    """

    SESSION_RESOURCES = "Session Resources"
    SESSION_HISTORY = "Session History"
    GIT_STATUS = "Git Status"
    PROJECT_STRUCTURE = "Project Structure"
    RESOURCE_CONTENTS = "Resource Contents"


CONTENT_SECTION_ORDER = (
    PayloadSection.SESSION_RESOURCES,
    PayloadSection.SESSION_HISTORY,
    PayloadSection.GIT_STATUS,
    PayloadSection.PROJECT_STRUCTURE,
    PayloadSection.RESOURCE_CONTENTS,
)

# Scope precedence for deduplication and partitioning: a path listed in more
# than one scope renders once under its highest-ranked scope (lowest rank).
# Unknown scopes rank above the legacy ``Turn`` scope so a pre-split caller
# keeps its behavior while the split scopes take precedence over it.
_SCOPE_RANK = {
    "Session": 0,
    "History": 1,
    "Resources": 2,
    "Turn": 4,
}
_UNKNOWN_SCOPE_RANK = 3


def _scope_rank(scope: str) -> int:
    """Return the precedence rank of a context scope; a lower rank wins."""
    return _SCOPE_RANK.get(scope, _UNKNOWN_SCOPE_RANK)


def _winning_scopes(scoped_paths: Dict[str, List[str]]) -> Dict[str, str]:
    """Map each path to its highest-ranked scope, preserving first-seen order."""
    winners: Dict[str, str] = {}
    for scope, paths in scoped_paths.items():
        for path in paths:
            current = winners.get(path)
            if current is None or _scope_rank(scope) < _scope_rank(current):
                winners[path] = scope
    return winners


# Git C-quotes a path carrying a byte it cannot print plainly, spelling each
# offending byte as an escape. These are the single-byte escapes it emits; an
# octal escape spells a byte directly, which is why one non-ASCII character
# arrives as several of them.
_PORCELAIN_ESCAPE_BYTES = {
    "a": b"\a",
    "b": b"\b",
    "f": b"\f",
    "n": b"\n",
    "r": b"\r",
    "t": b"\t",
    "v": b"\v",
    "\\": b"\\",
    '"': b'"',
}

# The separator git writes between the two paths of a rename.
_PORCELAIN_RENAME_ARROW = " -> "

# The trailing slash marking an entry as a whole directory rather than one file,
# which is how a collapsed untracked tree is reported.
_PORCELAIN_DIRECTORY_SUFFIX = "/"

_OCTAL_DIGITS = frozenset("01234567")
_OCTAL_ESCAPE_LENGTH = 3

# The shortest quoted field: an opening and a closing quote around nothing.
_MIN_QUOTED_FIELD_LENGTH = 2


def _decode_porcelain_path(field: str) -> str:
    """Decode one porcelain path field into the path the workspace carries.

    Git quotes a path that carries a space, a quote, or a byte outside ASCII,
    spelling each offending byte as an escape. Those escapes describe bytes
    rather than characters — ``"t\\303\\244dy.md"`` is the UTF-8 spelling of
    ``tädy.md`` — so they are collected as bytes and only then read as text.
    An unquoted field is already the plain path and passes through unchanged.
    """
    if len(field) < _MIN_QUOTED_FIELD_LENGTH or field[0] != '"' or field[-1] != '"':
        return field

    body = field[1:-1]
    decoded = bytearray()
    index = 0
    while index < len(body):
        char = body[index]
        if char != "\\":
            decoded.extend(char.encode("utf-8"))
            index += 1
            continue

        index += 1
        octal = body[index : index + _OCTAL_ESCAPE_LENGTH]
        if len(octal) == _OCTAL_ESCAPE_LENGTH and _OCTAL_DIGITS.issuperset(octal):
            decoded.append(int(octal, 8))
            index += _OCTAL_ESCAPE_LENGTH
            continue

        if index >= len(body):
            decoded.extend(b"\\")
            break

        escape = body[index]
        decoded.extend(_PORCELAIN_ESCAPE_BYTES.get(escape, escape.encode("utf-8")))
        index += 1

    return decoded.decode("utf-8", errors="replace")


def _porcelain_destination(field: str) -> str:
    """Return the renamed-to path of a porcelain field, arrow outside quotes.

    Git quotes each side of a rename independently, so a name carrying its own
    `` -> `` keeps it inside its quotes while only the separator sits between
    them. A field without a separator is its own destination.
    """
    in_quotes = False
    escaped = False
    for index, char in enumerate(field):
        if escaped:
            escaped = False
        elif in_quotes and char == "\\":
            escaped = True
        elif char == '"':
            in_quotes = not in_quotes
        elif not in_quotes and field.startswith(_PORCELAIN_RENAME_ARROW, index):
            return field[index + len(_PORCELAIN_RENAME_ARROW) :]
    return field


def _resolve_status(parsed_status: Dict[str, str], path: str) -> str:
    """Resolve a row's badge code, borrowing a collapsed ancestor directory.

    Git reports a brand-new directory as one entry — ``?? freshdir/`` — instead
    of one row per file beneath it, so a file inside such a tree owns no key and
    inherits the nearest reported ancestor directory. Only a directory-shaped
    key is inherited: every file-level entry, tracked or untracked, states its
    own exact path.
    """
    exact = parsed_status.get(path)
    if exact is not None:
        return exact

    parts = path.split("/")
    for depth in range(len(parts) - 1, 0, -1):
        ancestor = "/".join(parts[:depth]) + _PORCELAIN_DIRECTORY_SUFFIX
        inherited = parsed_status.get(ancestor)
        if inherited is not None:
            return inherited
    return ""


class ContextService(IGetContextUseCase):
    """
    Application service for orchestrating the gathering of project context.
    """

    def __init__(  # noqa: PLR0913 - injects the port set plus optional handles
        self,
        file_system_manager: IFileSystemManager,
        repo_tree_generator: IRepoTreeGenerator,
        environment_inspector: IEnvironmentInspector,
        llm_client: ILlmClient,
        web_content_service: WebContentService,
        config_service: Optional[IConfigService] = None,
        pdf_extractor: Optional[IPdfExtractor] = None,
    ):
        self._file_system_manager = file_system_manager
        self._repo_tree_generator = repo_tree_generator
        self._environment_inspector = environment_inspector
        self._llm_client = llm_client
        self._config_service = config_service
        self._pdf_extractor = pdf_extractor
        self._web_content_service = web_content_service

    def get_context(  # noqa: PLR0913
        self,
        context_files: Optional[Dict[str, Sequence[str]]] = None,
        include_tokens: bool = True,
        agent_name: str = "Unknown",
        total_window: int = 0,
        current_turn: Optional[str] = None,
        system_prompt_tokens: int = 0,
        session_root: Optional[str] = None,
        model: Optional[str] = None,
        session_cost: Optional[float] = None,
    ) -> ProjectContext:
        """
        Gathers all project context information by orchestrating its dependencies.
        """
        system_info = self._environment_inspector.get_environment_info()
        git_status = self._environment_inspector.get_git_status()
        repo_tree = self._repo_tree_generator.generate_tree()

        scoped_paths, all_resolved_paths = self._resolve_scoped_paths(context_files)

        local_paths = [p for p in all_resolved_paths if not is_url(p)]
        urls = [p for p in all_resolved_paths if is_url(p)]

        pdf_paths = [p for p in local_paths if is_pdf_source(p)]
        image_paths = [p for p in local_paths if is_image_source(p)]
        text_paths = [
            p for p in local_paths if not is_pdf_source(p) and not is_image_source(p)
        ]
        file_contents = self._file_system_manager.read_files_in_vault(text_paths)
        file_contents.update(self._read_pdf_contents(pdf_paths))
        # Truncate-first: cap plan.md content before both the embed and the
        # token count, so pruning budgets track real window impact.
        file_contents = self._cap_plan_contents(file_contents)
        image_attachments = self._read_image_attachments(image_paths)

        fetch_failures: Dict[str, str] = {}
        url_image_data: Dict[str, bytes] = {}
        if urls:
            bodies, fetch_failures, url_attachments, url_image_data = (
                self._project_outcomes(
                    self._web_content_service.fetch_many(
                        urls, session_root=session_root
                    )
                )
            )
            file_contents.update(bodies)
            image_attachments.update(url_attachments)

        content, attachments = self._format_content(
            repo_tree,
            scoped_paths,
            file_contents,
            fetch_failures,
            image_attachments,
            git_status,
            session_root,
        )
        # Runtime closes the document: both assembly paths join header + content,
        # so only the tail of content lands at the payload's end.
        content = f"{content}\n\n## Runtime\n" + "\n".join(
            self._format_runtime_rows(system_info, current_turn)
        )
        content_tokens = (
            self._count_text_tokens(content, model) if include_tokens else 0
        )

        # One keyword serves both token counting and the reviewer's model row,
        # so the displayed model can never drift from the counted one.
        model_name = (str(model).strip() if model else "") or "Unknown"

        return ProjectContext(
            header=self._format_header(system_info),
            content=content,
            scoped_paths=scoped_paths,
            git_status=git_status,
            items=self._collect_items(
                scoped_paths,
                file_contents,
                git_status,
                include_tokens,
                image_attachments,
                model,
            ),
            agent_name=agent_name,
            total_window=total_window,
            system_prompt_tokens=system_prompt_tokens,
            content_tokens=content_tokens,
            session_root=session_root,
            model_name=model_name,
            session_cost=session_cost,
            attachments=attachments,
            attachment_data=url_image_data,
        )

    def _cap_plan_contents(
        self, file_contents: Dict[str, Optional[str]]
    ) -> Dict[str, Optional[str]]:
        """Cap ``plan.md`` content at ``plan.max_lines`` before embedding/counting.

        Truncate-first: the embedded window and the pruning token counts both
        read this same map, so capping here makes ``token_count`` track the
        capped length. Only ``plan.md`` files are capped; a not-found entry
        (``None``) passes through unchanged.
        """
        max_lines = self._resolve_plan_max_lines()
        for path, content in file_contents.items():
            if content is not None and path.endswith("plan.md"):
                file_contents[path] = self._cap_plan_content(content, max_lines)
        return file_contents

    def _cap_plan_content(self, content: str, max_lines: int) -> str:
        """Head-truncate a plan with a hint-less ``[Showing first N of M lines.]`` notice."""
        if not content or max_lines <= 0:
            return content
        total_lines = len(content.splitlines())
        if total_lines <= max_lines:
            return content
        hint = f"[Showing first {max_lines} of {total_lines} lines.]"
        return truncate_lines(content, max_lines=max_lines, direction="head", hint=hint)

    def _resolve_plan_max_lines(self) -> int:
        """Resolve the plan context cap, falling back to the schema default."""
        return self._resolve_max_lines(
            "plan.max_lines", DEFAULT_APP_CONFIG.plan.max_lines
        )

    def _resolve_read_max_lines(self) -> int:
        """Resolve the extracted-PDF cap, falling back to the schema default."""
        return self._resolve_max_lines(
            "read.max_lines", DEFAULT_APP_CONFIG.read.max_lines
        )

    def _resolve_max_lines(self, setting_key: str, default: int) -> int:
        """Read a ``*.max_lines`` setting, falling back to its schema default."""
        if self._config_service is None:
            return default
        value = self._config_service.get_setting(setting_key, default)
        return value if value is not None else default

    def _project_outcomes(
        self, outcomes: Mapping[str, CachedWebContent]
    ) -> tuple[
        Dict[str, Optional[str]],
        Dict[str, str],
        Dict[str, ImageAttachment],
        Dict[str, bytes],
    ]:
        """Project fetch outcomes onto body, failure, and image maps.

        A body outcome contributes its text; a failure outcome contributes no
        body and states its recorded reason, so the section renderer can name the
        cause instead of implying a mistyped local path. An image outcome
        contributes its attachment and raw bytes, so it renders and rides exactly
        like a local image. The maps stay separate so a body, a reason, and an
        image can never be mistaken for one another.
        """
        bodies: Dict[str, Optional[str]] = {}
        failures: Dict[str, str] = {}
        image_attachments: Dict[str, ImageAttachment] = {}
        image_data: Dict[str, bytes] = {}
        for url, record in outcomes.items():
            if record.is_failure:
                bodies[url] = None
                failures[url] = record.failure_reason
            elif record.is_image:
                payload = record.image_payload
                image_attachments[url] = build_image_attachment(url, payload)
                image_data[url] = payload
            else:
                bodies[url] = record.body
        return bodies, failures, image_attachments, image_data

    def _read_pdf_contents(self, pdf_paths: Sequence[str]) -> Dict[str, Optional[str]]:
        """Extract each PDF resource's text layer so no raw bytes are embedded.

        Context assembly embeds resources verbatim, so a PDF path in the working
        set must arrive as extracted text. A path that vanished from disk keeps
        the not-found shape the vault read returns for text resources.
        """
        if not pdf_paths:
            return {}
        extractor = self._pdf_extractor
        assert extractor is not None, (
            "pdf_extractor port is required to embed a PDF context resource"
        )
        max_lines = self._resolve_read_max_lines()
        contents: Dict[str, Optional[str]] = {}
        for path in pdf_paths:
            try:
                data = self._file_system_manager.read_file_bytes(path)
            except FileNotFoundError:
                contents[path] = None
                continue
            text = extractor.extract_text(data, source=path)
            contents[path] = cap_extracted_text(text, max_lines)
        return contents

    def _read_image_attachments(
        self, image_paths: Sequence[str]
    ) -> Dict[str, Optional[ImageAttachment]]:
        """Read each image's bytes so its reference and attachment agree.

        Context assembly embeds resources verbatim, so an image path must not
        reach the UTF-8 text reader. A vanished artifact keeps an image-not-found
        shape the section renderer turns into a marker, while the parsed pixel
        dimensions let the budget guard charge a family-aware figure.
        """
        attachments: Dict[str, Optional[ImageAttachment]] = {}
        for path in image_paths:
            try:
                data = self._file_system_manager.read_file_bytes(path)
            except FileNotFoundError:
                attachments[path] = None
                continue
            attachments[path] = build_image_attachment(path, data)
        return attachments

    def _resolve_scoped_paths(
        self, context_files: Optional[Dict[str, Sequence[str]]]
    ) -> tuple[Dict[str, List[str]], List[str]]:
        """Resolves raw context files into scoped and deduplicated absolute paths."""
        if not context_files:
            raw_paths = self._file_system_manager.get_context_paths()
            all_paths = resolve_context_entries(raw_paths, self._file_system_manager)
            return {"Default": all_paths}, all_paths

        # Backward compatibility: handle list of files
        if isinstance(context_files, list):
            context_files = {"Default": context_files}

        scoped_paths: Dict[str, List[str]] = {}
        all_resolved_paths: List[str] = []

        for scope, files in context_files.items():
            paths = resolve_context_entries(files, self._file_system_manager)
            scoped_paths[scope] = paths
            for p in paths:
                if p not in all_resolved_paths:
                    all_resolved_paths.append(p)

        return scoped_paths, all_resolved_paths

    def _collect_items(  # noqa: PLR0913 - one seam threads the payload's item inputs
        self,
        scoped_paths: Dict[str, List[str]],
        file_contents: Dict[str, Optional[str]],
        git_status: Optional[str],
        include_tokens: bool,
        image_attachments: Mapping[str, Optional[ImageAttachment]],
        model: Optional[str] = None,
    ) -> List[ContextItem]:
        """
        Orchestrates the assembly of ContextItem metadata DTOs.
        Deduplicates by path, keeping the highest-ranked scope for each path.
        """
        parsed_status = self._parse_git_status(git_status)
        path_to_tokens = self._get_path_to_tokens(
            scoped_paths,
            file_contents,
            include_tokens,
            image_attachments,
            model,
        )

        # Keep the highest-ranked scope for each path; first-seen wins a tie.
        winning_scope = _winning_scopes(scoped_paths)
        return [
            ContextItem(
                path=path,
                token_count=path_to_tokens.get(path, 0),
                git_status=_resolve_status(parsed_status, path),
                scope=scope,
            )
            for path, scope in winning_scope.items()
        ]

    def _count_text_tokens(self, text: str, model: Optional[str]) -> int:
        """Count tokens with the effective model, preserving the no-model shape.

        A caller without an effective model issues the same single-argument call
        as before, so existing call-argument assertions and side-effect fakes
        that accept only the text stay valid.
        """
        if model:
            return self._llm_client.get_text_token_count(text, model=model)
        return self._llm_client.get_text_token_count(text)

    def _count_image_tokens(
        self, attachment: ImageAttachment, model: Optional[str]
    ) -> int:
        """Estimate the provider's image cost from the attachment's dimensions.

        litellm charges one flat figure per image regardless of resolution, so
        the item figure comes from the family-aware estimate the budget guard
        also uses, keyed on the model's provider family and the pixel geometry.
        """
        return estimate_image_tokens(model, attachment.width, attachment.height)

    def _get_path_to_tokens(  # noqa: PLR0913 - mirrors _collect_items' shared inputs
        self,
        scoped_paths: Dict[str, List[str]],
        file_contents: Dict[str, Optional[str]],
        include_tokens: bool,
        image_attachments: Mapping[str, Optional[ImageAttachment]],
        model: Optional[str] = None,
    ) -> Dict[str, int]:
        """Calculates token counts for all unique files in parallel."""
        if not include_tokens:
            return {}

        unique_paths = list(set().union(*scoped_paths.values()))
        if not unique_paths:
            return {}

        token_counts = {}

        def get_count(path: str) -> tuple[str, int]:
            if path in image_attachments:
                attachment = image_attachments[path]
                if attachment is None:
                    return path, 0
                return path, self._count_image_tokens(attachment, model)
            content = file_contents.get(path) or ""
            return path, self._count_text_tokens(content, model)

        # Parallelize to handle large repositories without stalling the UI.
        # We use a ThreadPoolExecutor as token counting is often offloaded or involves latency.
        # Disable parallelization in tests to avoid pyfakefs deadlocks.
        import os

        max_workers = 10 if not os.environ.get("TEDDY_TESTING") else 1
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_path = {
                executor.submit(get_count, path): path for path in unique_paths
            }
            for future in concurrent.futures.as_completed(future_to_path):
                path, count = future.result()
                token_counts[path] = count

        return token_counts

    def _parse_git_status(self, git_status: Optional[str]) -> Dict[str, str]:
        """Parses porcelain git status output into a map of path -> status code."""
        if not git_status:
            return {}

        # Minimum length for "XY path" format
        min_line_length = 4
        status_map = {}
        for line in git_status.splitlines():
            # The porcelain branch header carries no file status.
            if line.startswith("##"):
                continue
            if len(line) >= min_line_length:
                code = line[:2].strip()
                field = line[3:].strip()

                # A rename line reads "old -> new"; key the badge by the new path.
                # The destination is selected before decoding, because an escape
                # can never spell the separator while a quoted name can carry it.
                path = _decode_porcelain_path(_porcelain_destination(field))

                # Guideline: Map ?? to U (Untracked)
                if code == "??":
                    code = "U"

                status_map[path] = code

        return status_map

    def _format_header(self, system_info: Dict[str, str]) -> str:
        """Formats the byte-stable header of constant environment facts."""
        header_parts = [
            "# Project Context",
            "\n## System Information",
            f"- **CWD:** {system_info.get('cwd', 'N/A')}",
            f"- **OS:** {system_info.get('os_name', 'N/A')} {system_info.get('os_version', 'N/A')}".strip(),
            f"- **Shell:** {system_info.get('shell', 'N/A')}",
        ]
        return "\n".join(header_parts)

    def _format_content(  # noqa: PLR0913 - threads the full payload state in one seam
        self,
        repo_tree: str,
        scoped_paths: Dict[str, List[str]],
        file_contents: Dict[str, Optional[str]],
        fetch_failures: Mapping[str, str],
        image_attachments: Mapping[str, Optional[ImageAttachment]],
        git_status: Optional[str] = None,
        session_root: Optional[str] = None,
    ) -> tuple[str, List[ImageAttachment]]:
        """Formats the main content and collects its image attachments in render order."""
        session_resources, session_paths, resource_paths = self._partition_paths(
            scoped_paths, session_root
        )
        session_resource_parts, session_resource_attachments = (
            self._format_file_section(
                PayloadSection.SESSION_RESOURCES.value,
                session_resources,
                file_contents,
                fetch_failures,
                image_attachments,
            )
        )
        resource_parts, resource_attachments = self._format_file_section(
            PayloadSection.RESOURCE_CONTENTS.value,
            resource_paths,
            file_contents,
            fetch_failures,
            image_attachments,
        )
        section_bodies = {
            PayloadSection.SESSION_RESOURCES: session_resource_parts,
            PayloadSection.SESSION_HISTORY: self._format_session_history(
                session_paths, file_contents, session_root
            ),
            PayloadSection.GIT_STATUS: self._format_git_status_section(git_status),
            PayloadSection.PROJECT_STRUCTURE: self._format_project_structure_section(
                repo_tree
            ),
            PayloadSection.RESOURCE_CONTENTS: resource_parts,
        }
        content_parts: List[str] = []
        for section in CONTENT_SECTION_ORDER:
            content_parts.extend(section_bodies[section])
        return (
            "\n".join(content_parts),
            session_resource_attachments + resource_attachments,
        )

    def _format_git_status_section(self, git_status: Optional[str]) -> List[str]:
        """The Git Status heading plus its fenced body, empty when unavailable."""
        body = (
            embed_in_fence(git_status, "")
            if isinstance(git_status, str) and git_status
            else ""
        )
        return [f"\n## {PayloadSection.GIT_STATUS.value}", body]

    def _format_project_structure_section(self, repo_tree: str) -> List[str]:
        """The Project Structure heading, its limit subtitle, and the tree fence."""
        return [
            f"\n## {PayloadSection.PROJECT_STRUCTURE.value}",
            self._format_tree_subtitle(),
            f"```\n{repo_tree}\n```",
        ]

    def _format_tree_subtitle(self) -> str:
        """State both tree limits once, so the compact notices stay meaningful."""
        return (
            f"*Tree capped at depth {self._repo_tree_generator.max_depth} "
            f"and {self._repo_tree_generator.max_children} entries per subdirectory: "
            "truncated directories show entry counts only.*"
        )

    def _format_file_section(
        self,
        heading: str,
        paths: List[str],
        file_contents: Dict[str, Optional[str]],
        fetch_failures: Mapping[str, str],
        image_attachments: Mapping[str, Optional[ImageAttachment]],
    ) -> tuple[List[str], List[ImageAttachment]]:
        """Formats a resource-bearing section and collects its images in order.

        A recorded fetch failure states its reason in place of the missing marker,
        because a rejected request is not a mistyped local path. Only a URL ever
        enters the reason map, so every local path keeps the missing-file marker.
        An image path renders its reference line (or an image-not-found marker)
        and contributes the matching attachment in the same pass, so the request's
        attachment order can never disagree with the rendered order.
        """
        if not paths:
            return [], []

        parts = [f"\n## {heading}"]
        attachments: List[ImageAttachment] = []
        for path in paths:
            parts.append("\n---")
            if is_url(path):
                parts.append(f"### [{path}]({path})")
            else:
                parts.append(f"### [{path}](/{path})")
            if path in image_attachments:
                attachment = image_attachments[path]
                if attachment is None:
                    parts.append("```\n--- IMAGE NOT FOUND ---\n```")
                else:
                    parts.append(f"```\n{image_reference_line(attachment)}\n```")
                    attachments.append(attachment)
                continue
            reason = fetch_failures.get(path)
            content = file_contents.get(path)
            if reason is not None:
                parts.append(f"```\n--- FETCH FAILED: {reason} ---\n```")
            elif content is not None:
                lang = get_language_from_path(path)
                parts.append(embed_in_fence(content, lang))
            else:
                parts.append("```\n--- FILE NOT FOUND ---\n```")
        return parts, attachments

    def _partition_paths(
        self,
        scoped_paths: Dict[str, List[str]],
        session_root: Optional[str],
    ) -> tuple[List[str], List[str], List[str]]:
        """Split paths into session resources, own history, and the working set.

        A path listed in more than one scope lands in the bucket of its
        highest-ranked scope, so it renders once. ``Turn`` and ``Resources`` load
        the working set; ``Session``, ``History``, and an unknown scope hoist into
        Session Resources. Own-session history never hoists because it renders
        chronologically under Session History. Both session-mode rules need a
        session root: without one there is no history to append to, so a
        ``sessions/`` path is an ordinary resource.
        """
        working_scopes = {"Turn", "Resources"}
        winning_scope = _winning_scopes(scoped_paths)

        owned = list(winning_scope)
        own_history = {
            p: is_own_session_path(p, session_root) if session_root else False
            for p in owned
        }
        session_paths = [p for p in owned if own_history[p]]
        session_resources = (
            [
                p
                for p in owned
                if not own_history[p] and winning_scope[p] not in working_scopes
            ]
            if session_root
            else []
        )
        resource_paths = [
            p for p in owned if not own_history[p] and p not in session_resources
        ]
        return session_resources, session_paths, resource_paths

    def _format_runtime_rows(
        self, system_info: Dict[str, str], current_turn: Optional[str]
    ) -> List[str]:
        """The three per-turn key-value rows that always change."""
        return [
            f"- **Current Date:** {system_info.get('current_date', 'N/A')}",
            f"- **Current Time:** {system_info.get('current_time', 'N/A')}",
            f"- **Current Turn:** {current_turn or 'N/A'}",
        ]

    def _format_session_history(
        self,
        session_paths: List[str],
        file_contents: Dict[str, Optional[str]],
        session_root: Optional[str] = None,
    ) -> List[str]:
        """Formats the session history section."""
        if not session_paths:
            return []

        recognized_session_paths = [
            p for p in session_paths if is_session_history_path(p, session_root)
        ]
        if not recognized_session_paths:
            return []

        recognized_session_paths.sort(key=get_session_history_sort_key)
        parts = [f"\n## {PayloadSection.SESSION_HISTORY.value}"]
        for path in recognized_session_paths:
            disp_name = get_session_history_display_name(path, session_root)
            content = file_contents.get(path) or ""
            content_str = content.strip()
            lang = get_language_from_path(path)
            parts.append(f"\n### {disp_name}")
            parts.append(embed_in_fence(content_str, lang))
        return parts
