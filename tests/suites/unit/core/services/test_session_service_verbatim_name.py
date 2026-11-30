"""Verbatim session folder fragment tests (Slice 00-57).

``create_session`` treats ``SessionOptions.name`` as the final folder fragment,
so the value must be exactly one portable path segment: kept verbatim when it
is, and rejected with ``InvalidSessionNameError`` before any directory is
claimed when it is not.
"""

from datetime import datetime

import pytest

from teddy_executor.core.domain.models.exceptions import InvalidSessionNameError
from teddy_executor.core.domain.models.session import SessionOptions
from teddy_executor.core.ports.outbound.prompt_manager import IPromptManager
from teddy_executor.core.ports.outbound.session_manager import ISessionManager
from teddy_executor.core.ports.outbound.time_service import ITimeService
from teddy_executor.core.services.session_service import _validate_session_fragment

UNPORTABLE_FRAGMENTS = [
    "",
    "   ",
    "../escape",
    "a/b",
    "a\\b",
    "a:b",
    'a"b',
    "a<b",
    "a>b",
    "a|b",
    "a?b",
    "a*b",
    "trailing.",
    "trailing ",
    "control\x00char",
]


@pytest.mark.parametrize("fragment", UNPORTABLE_FRAGMENTS)
def test_create_session_rejects_unportable_fragments(env, fragment):
    """No directory is claimed for a fragment that cannot be one path segment."""
    service = env.get_service(ISessionManager)
    mock_fs = env.get_mock_filesystem()

    with pytest.raises(InvalidSessionNameError):
        service.create_session(SessionOptions(name=fragment, agent_name="pathfinder"))

    mock_fs.create_directory_exclusive.assert_not_called()


def test_create_session_claims_the_fragment_verbatim(env):
    """The claimed root keeps the fragment exactly as given, prefix aside."""
    mock_time = env.mock_port(ITimeService)
    mock_time.now.return_value = datetime(2026, 11, 30, 12, 0, 0)
    mock_time.now_utc.return_value = datetime(2026, 11, 30, 12, 0, 0)
    mock_prompts = env.mock_port(IPromptManager)
    mock_prompts.get_available_agents.return_value = []
    service = env.get_service(ISessionManager)
    mock_fs = env.get_mock_filesystem()
    mock_fs.read_file.side_effect = lambda path: (
        "README.md" if path == ".teddy/init.context" else ""
    )
    mock_fs.path_exists.side_effect = lambda path: path == ".teddy/init.context"

    # Prompt resolution aborts the bootstrap after the root has been claimed,
    # which is enough to observe the folder fragment the name produces.
    with pytest.raises(ValueError):
        service.create_session(
            SessionOptions(name="Auth 2.0 Rewrite", agent_name="pathfinder")
        )

    mock_fs.create_directory_exclusive.assert_called_once_with(
        ".teddy/sessions/20261130_120000-Auth 2.0 Rewrite"
    )


def test_validate_keeps_a_long_fragment_in_full():
    """The 40-character cap is a slug rule, not a folder rule."""
    fragment = "build-the-complete-authentication-and-authorization-layer"

    assert _validate_session_fragment(fragment) == fragment


def test_validate_keeps_non_ascii_fragments_verbatim():
    """Only the slug path drops non-ASCII; a typed name survives unaltered."""
    assert _validate_session_fragment("Auth 2.0 Änderung") == "Auth 2.0 Änderung"
