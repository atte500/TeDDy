"""Contract tests for the canonical context-payload scenarios.

The scenarios exist so a context-service test can drive the session-resources
partition without real session directories. These tests pin the shape the
scenarios promise: both scope keys always present, declaration order preserved,
one deterministic content string per path, and exactly one partition branch per
canonical path.
"""

from teddy_executor.core.utils.markdown import is_own_session_path
from tests.harness.setup.context_scenarios import (
    COSTED_SESSION,
    HISTORY_DOCUMENT,
    MIXED_SCOPES,
    OWN_HISTORY_REQUEST,
    RESOURCE_DOCUMENT,
    SESSION_DOCUMENT,
    SESSION_ROOT,
    SPLIT_SCOPES,
    TURN_DOCUMENT,
    content_for,
    context_scenario,
    split_context_scenario,
)


def test_mixed_scopes_pairs_a_session_document_own_history_and_a_turn_path():
    """The canonical bundle carries exactly the three paths the partition needs."""
    scenario = MIXED_SCOPES

    assert scenario.session_root == SESSION_ROOT
    assert scenario.context_files == {
        "Session": [SESSION_DOCUMENT, OWN_HISTORY_REQUEST],
        "Turn": [TURN_DOCUMENT],
    }
    assert set(scenario.file_contents) == {
        SESSION_DOCUMENT,
        OWN_HISTORY_REQUEST,
        TURN_DOCUMENT,
    }


def test_both_scope_keys_survive_an_empty_scenario():
    """An empty mapping reads as "no context files given", so the builder keeps
    both keys to express an empty payload instead of the default vault."""
    scenario = context_scenario()

    assert scenario.context_files == {"Session": [], "Turn": []}
    assert scenario.file_contents == {}


def test_scope_lists_preserve_declaration_order():
    """Session order is the user's knob, so the builder must not sort."""
    scenario = context_scenario(session=["b.md", "a.md"], turn=["c.py"])

    assert scenario.context_files["Session"] == ["b.md", "a.md"]
    assert scenario.context_files["Turn"] == ["c.py"]


def test_content_is_deterministic_and_unique_per_path():
    assert content_for(SESSION_DOCUMENT) == content_for(SESSION_DOCUMENT)
    assert content_for(SESSION_DOCUMENT) != content_for(TURN_DOCUMENT)
    assert content_for(TURN_DOCUMENT) == MIXED_SCOPES.file_contents[TURN_DOCUMENT]


def test_a_path_in_both_scopes_carries_one_content_entry():
    scenario = context_scenario(session=[TURN_DOCUMENT], turn=[TURN_DOCUMENT])

    assert scenario.context_files["Session"] == [TURN_DOCUMENT]
    assert scenario.context_files["Turn"] == [TURN_DOCUMENT]
    assert scenario.file_contents == {TURN_DOCUMENT: content_for(TURN_DOCUMENT)}


def test_get_context_kwargs_forwards_every_seam_keyword():
    """One forwarding helper covers the whole seam, so a service test never
    hand-assembles the keyword dict."""
    scenario = MIXED_SCOPES

    assert scenario.get_context_kwargs() == {
        "context_files": scenario.context_files,
        "session_root": SESSION_ROOT,
        "model": None,
        "session_cost": None,
    }


def test_the_costed_bundle_adds_an_identity_and_a_recorded_cost_to_the_mixed_scopes():
    """The costed bundle is the partition payload plus the reviewer's two rows."""
    scenario = COSTED_SESSION

    assert scenario.context_files == MIXED_SCOPES.context_files
    assert scenario.model == "openrouter/~deepseek/deepseek-flash-latest"
    assert scenario.session_cost == 0.42
    assert scenario.get_context_kwargs()["model"] == scenario.model
    assert scenario.get_context_kwargs()["session_cost"] == 0.42


def test_each_canonical_path_drives_exactly_one_partition_branch():
    """Guards the fixture: if a path changed branch, the scenario would silently
    stop exercising the case it is named for."""
    assert is_own_session_path(SESSION_DOCUMENT, SESSION_ROOT) is False
    assert is_own_session_path(OWN_HISTORY_REQUEST, SESSION_ROOT) is True
    assert is_own_session_path(TURN_DOCUMENT, SESSION_ROOT) is False


def test_split_builder_always_emits_the_three_split_manifest_scopes():
    """An empty split mapping keeps all three scope keys present, exactly as
    the two-scope builder keeps both."""
    scenario = split_context_scenario()

    assert scenario.context_files == {"Session": [], "History": [], "Resources": []}
    assert scenario.file_contents == {}


def test_split_scopes_pairs_one_path_per_split_manifest_scope():
    """The canonical split bundle carries a session document, an own-history
    record, and a working-set resource, one per scope."""
    scenario = SPLIT_SCOPES

    assert scenario.context_files == {
        "Session": [SESSION_DOCUMENT],
        "History": [HISTORY_DOCUMENT],
        "Resources": [RESOURCE_DOCUMENT],
    }
    assert set(scenario.file_contents) == {
        SESSION_DOCUMENT,
        HISTORY_DOCUMENT,
        RESOURCE_DOCUMENT,
    }


def test_split_builder_preserves_order_and_forwards_the_same_seam_keywords():
    """Declaration order is the user's knob, and the seam forwarding stays
    identical to the two-scope builder."""
    scenario = split_context_scenario(
        session=["b.md", "a.md"],
        history=["turn.md"],
        resources=["c.py"],
        model="openrouter/~deepseek/deepseek-flash-latest",
        session_cost=0.5,
    )

    assert scenario.context_files == {
        "Session": ["b.md", "a.md"],
        "History": ["turn.md"],
        "Resources": ["c.py"],
    }
    assert scenario.get_context_kwargs() == {
        "context_files": scenario.context_files,
        "session_root": SESSION_ROOT,
        "model": "openrouter/~deepseek/deepseek-flash-latest",
        "session_cost": 0.5,
    }
