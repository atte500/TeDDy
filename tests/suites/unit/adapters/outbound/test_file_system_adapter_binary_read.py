"""Contract tests: a binary text read surfaces a task-level ``BinaryFileError``.

Reading a non-UTF-8 payload through the text path must name the path and raise a
``TeddyError`` rather than let a raw ``UnicodeDecodeError`` escape the adapter
boundary. ``resolve_paths_from_files`` keeps skipping such a file so a binary
``.context`` listing cannot crash context resolution.
"""

from __future__ import annotations

import pytest

from teddy_executor.adapters.outbound.local_file_system_adapter import (
    LocalFileSystemAdapter,
)
from teddy_executor.core.domain.models.exceptions import BinaryFileError
from teddy_executor.core.ports.inbound.edit_simulator import IEditSimulator
from tests.harness.setup.mocking import POSIXPathMock

BINARY_PAYLOAD = b"PK\x03\x04\xff\x00binary"


@pytest.fixture
def adapter(tmp_path) -> LocalFileSystemAdapter:
    return LocalFileSystemAdapter(
        edit_simulator=POSIXPathMock(spec=IEditSimulator), root_dir=str(tmp_path)
    )


def test_read_raw_file_names_the_path_when_content_is_binary(adapter, tmp_path):
    (tmp_path / "archive.zip").write_bytes(BINARY_PAYLOAD)

    with pytest.raises(BinaryFileError) as excinfo:
        adapter.read_raw_file("archive.zip")

    assert excinfo.value.path == "archive.zip"


def test_read_file_names_the_path_when_content_is_binary(adapter, tmp_path):
    (tmp_path / "archive.zip").write_bytes(BINARY_PAYLOAD)

    with pytest.raises(BinaryFileError) as excinfo:
        adapter.read_file("archive.zip")

    assert excinfo.value.path == "archive.zip"


def test_resolve_paths_from_files_skips_a_binary_context_file(adapter, tmp_path):
    (tmp_path / ".context").write_bytes(BINARY_PAYLOAD)

    assert adapter.resolve_paths_from_files([".context"]) == []
