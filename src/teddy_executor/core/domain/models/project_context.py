from dataclasses import dataclass


from typing import Dict, List, Optional


from dataclasses import field


@dataclass
class ContextItem:
    """
    Metadata for a single context file.

    Attributes:
        path: The relative file path.
        token_count: Estimated token size.
        git_status: 2-char git status code.
        scope: Source scope (Session/History/Resources).
        selected: Whether the file is selected for the next turn.
        auto_prune_reason: Reason for pre-deselection, if any.
    """

    path: str
    token_count: int
    git_status: str
    scope: str
    selected: bool = True
    auto_prune_reason: Optional[str] = None


@dataclass(frozen=True)
class ImageAttachment:
    """
    A local raster image carried alongside the payload as an attachment.

    Attributes:
        path: The resource path as the agent named it.
        media_type: The media type sniffed from the payload's magic bytes.
        width: The image width in pixels.
        height: The image height in pixels.
        byte_size: The payload size in bytes.
        digest: A digest of the raw bytes, so identical images share an identity.
    """

    path: str
    media_type: str
    width: int
    height: int
    byte_size: int
    digest: str


@dataclass
class ProjectContext:
    """
    A strictly-typed DTO representing the aggregated project context for display.

    Attributes:
        header: A string containing metadata about the context (e.g., CWD, OS).
        content: The main body of the context (e.g., file tree and contents).
        scoped_paths: A mapping of scope names (e.g., 'Session', 'History', 'Resources') to lists of file paths.
        git_status: An optional string containing the output of 'git status --porcelain -b'.
        items: Structured list of context files and metadata.
        agent_name: Name of the active agent.
        system_prompt_tokens: Token count of the system prompt.
        total_window: Total context window for the model.
        session_root: Optional root of the session the context was assembled for.
        model_name: The effective model answering this turn, ``Unknown`` if unresolved.
        session_cost: The session's accumulated cost, ``None`` when unrecorded and
            ``0.0`` when a free provider recorded a real zero.
        attachments: Local and remote raster images carried this turn, in render order.
        attachment_data: Raw bytes of URL-hosted images, keyed by URL, so request
            building can embed them without re-fetching.
    """

    header: str
    content: str
    scoped_paths: Dict[str, List[str]] = field(default_factory=dict)
    git_status: Optional[str] = None
    items: List[ContextItem] = field(default_factory=list)
    agent_name: str = "Unknown"
    system_prompt_tokens: int = 0
    content_tokens: int = 0
    total_window: int = 0
    session_root: Optional[str] = None
    model_name: str = "Unknown"
    session_cost: Optional[float] = None
    attachments: List[ImageAttachment] = field(default_factory=list)
    attachment_data: Dict[str, bytes] = field(default_factory=dict)
