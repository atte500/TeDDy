from dataclasses import dataclass, field
from typing import Optional


@dataclass(frozen=True)
class SessionOptions:
    """
    Options for initializing a new session.

    ``name`` is the final folder fragment, kept verbatim: the session directory
    is named ``YYYYmmdd_HHMMSS-<name>``, so the value must be exactly one
    portable path segment. Deriving a slug from a message is the caller's job.
    """

    name: str
    agent_name: str
    initial_request: Optional[str] = None
    additional_context: list[str] = field(default_factory=list)
    model: Optional[str] = None
    provider: Optional[str] = None
    mode: Optional[str] = None
