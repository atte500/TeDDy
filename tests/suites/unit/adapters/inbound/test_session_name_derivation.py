"""Handler-seam tests for ``_determine_session_name`` (Slice 00-57).

The CLI derives the session folder fragment before ``create_session`` sees it:
a supplied name is kept verbatim, a message is slugified, and an empty slug
falls back to ``"session"`` here rather than inside ``create_session``, so the
message path never hands the session service an empty fragment.
"""

from teddy_executor.adapters.inbound.session_cli_handlers import (
    _determine_session_name,
)


def test_supplied_name_is_kept_verbatim():
    """A typed name wins over the message and survives unaltered."""
    assert (
        _determine_session_name("Auth 2.0 Rewrite", "ignored message")
        == "Auth 2.0 Rewrite"
    )


def test_message_is_slugified():
    """Without a typed name the folder fragment derives from the message."""
    assert (
        _determine_session_name(None, "Fix bug 42 in the parser") == "fix-bug-42-parser"
    )


def test_stopword_only_message_falls_back_to_session():
    """``hi`` and ``hello`` are stopwords, so their slug is empty and unusable."""
    assert _determine_session_name(None, "hi") == "session"
    assert _determine_session_name(None, "hello") == "session"


def test_missing_name_and_message_falls_back_to_session_auto():
    """Neither a name nor a message leaves the auto-session fragment intact."""
    assert _determine_session_name(None, None) == "session-auto"
