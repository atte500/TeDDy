"""The one pipeline that turns manifest entries into a resolved roster.

A manifest states a set expression: every positive entry expands into what it
contains, and every exclusion subtracts the expansion of the path it names. The
roster is that union minus those subtractions, so entry order carries no meaning
and position can never let a positive entry defeat an exclusion.
"""

from teddy_executor.core.utils.context_paths import resolve_context_entries

URL = "https://example.com/spec.md"


def test_directory_entries_expand_into_the_files_beneath_them(mock_fs):
    mock_fs.is_dir.side_effect = lambda path: path == "src/utils"
    mock_fs.list_directory_recursive.return_value = [
        "src/utils/file1.py",
        "src/utils/file2.py",
        "src/utils/sub/file3.py",
    ]

    roster = resolve_context_entries(["src/main.py", "src/utils"], mock_fs)

    assert roster == [
        "src/main.py",
        "src/utils/file1.py",
        "src/utils/file2.py",
        "src/utils/sub/file3.py",
    ]
    mock_fs.list_directory_recursive.assert_called_once_with("src/utils")


def test_url_entries_never_reach_the_directory_probe(mock_fs):
    assert resolve_context_entries([URL], mock_fs) == [URL]

    probed = [call.args[0] for call in mock_fs.is_dir.call_args_list]
    assert URL not in probed


def test_a_nonexistent_entry_stays_a_literal_path(mock_fs):
    mock_fs.is_dir.return_value = False

    assert resolve_context_entries(["ghost.md"], mock_fs) == ["ghost.md"]


def test_excluding_a_file_subtracts_it_from_its_directory(mock_fs):
    mock_fs.is_dir.side_effect = lambda path: path == "docs"
    mock_fs.list_directory_recursive.return_value = ["docs/a.md", "docs/b.md"]

    assert resolve_context_entries(["docs", "!docs/a.md"], mock_fs) == ["docs/b.md"]


def test_excluding_a_directory_subtracts_its_whole_expansion(mock_fs):
    mock_fs.is_dir.side_effect = lambda path: path == "docs"
    mock_fs.list_directory_recursive.return_value = ["docs/a.md", "docs/b.md"]

    assert resolve_context_entries(["docs", "!docs"], mock_fs) == []


def test_excluding_a_manifest_subtracts_its_contribution(mock_fs):
    mock_fs.is_dir.side_effect = lambda path: path == "docs"
    mock_fs.list_directory_recursive.return_value = ["docs/a.md", "docs/b.md"]
    mock_fs.resolve_paths_from_files.side_effect = lambda paths: (
        ["docs/b.md"] if "nested.context" in paths else []
    )

    roster = resolve_context_entries(
        ["docs", "nested.context", "!nested.context"], mock_fs
    )

    assert roster == ["docs/a.md"]


def test_excluding_a_url_subtracts_exactly_that_url(mock_fs):
    assert resolve_context_entries([URL, f"!{URL}"], mock_fs) == []


def test_excluding_a_prefix_never_touches_a_sibling_directory(mock_fs):
    directories = {
        "docs": ["docs/a.md"],
        "docs-archive": ["docs-archive/a.md"],
    }
    mock_fs.is_dir.side_effect = lambda path: path in directories
    mock_fs.list_directory_recursive.side_effect = lambda path: directories[path]

    roster = resolve_context_entries(["docs", "docs-archive", "!docs"], mock_fs)

    assert roster == ["docs-archive/a.md"]


def test_entry_order_never_changes_the_roster(mock_fs):
    mock_fs.is_dir.side_effect = lambda path: path == "docs"
    mock_fs.list_directory_recursive.return_value = ["docs/a.md", "docs/b.md"]

    before = resolve_context_entries(["docs", "!docs/a.md"], mock_fs)
    after = resolve_context_entries(["!docs/a.md", "docs"], mock_fs)

    assert before == after == ["docs/b.md"]


def test_repeated_entries_collapse_to_one_roster_entry(mock_fs):
    mock_fs.is_dir.side_effect = lambda path: path == "docs"
    mock_fs.list_directory_recursive.return_value = ["docs/a.md"]

    roster = resolve_context_entries(["docs", "docs", "docs/a.md"], mock_fs)

    assert roster == ["docs/a.md"]


def test_windows_form_entries_exclude_the_same_posix_file(mock_fs):
    mock_fs.is_dir.return_value = False

    assert resolve_context_entries(["docs\\a.md", "!docs/a.md"], mock_fs) == []


def test_an_exclusion_inside_a_nested_manifest_subtracts_from_the_whole_roster(
    mock_fs,
):
    mock_fs.is_dir.side_effect = lambda path: path == "docs"
    mock_fs.list_directory_recursive.return_value = ["docs/a.md", "docs/b.md"]
    mock_fs.resolve_paths_from_files.side_effect = lambda paths: (
        ["!docs/b.md"] if "nested.context" in paths else []
    )

    roster = resolve_context_entries(["docs", "nested.context"], mock_fs)

    assert roster == ["docs/a.md"]


def test_a_manifest_excluding_itself_contributes_nothing_and_terminates(mock_fs):
    mock_fs.resolve_paths_from_files.side_effect = lambda paths: ["!loop.context"]

    assert resolve_context_entries(["loop.context"], mock_fs) == []


def test_the_roster_reads_alphabetically_whatever_the_entry_order(mock_fs):
    mock_fs.is_dir.return_value = False

    roster = resolve_context_entries(["zeta.md", "alpha.md", "middle.md"], mock_fs)

    assert roster == ["alpha.md", "middle.md", "zeta.md"]
