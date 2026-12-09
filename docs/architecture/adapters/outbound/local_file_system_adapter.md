# Component Design: LocalFileSystemAdapter
- **Status:** Implemented
- **Classification:** Outbound Adapter
- **Source:** [`src/teddy_executor/adapters/outbound/local_file_system_adapter.py`](/src/teddy_executor/adapters/outbound/local_file_system_adapter.py)

## Purpose
Implements the `IFileSystemManager` outbound port for the local disk. It resolves every path against a controlled project root, applies exclusive-create and newline-deterministic write semantics, and delegates fuzzy edits to the `IEditSimulator`.

## Consumers
- [`ActionFactory`](../../core/services/action_factory.md): Binds the create, edit, local read, move, and remove methods to their actions.
- [`ExecutionOrchestrator`](../../core/services/execution_orchestrator.md): Reads plan files and writes temporary plans.
- [`PlanValidator`](../../core/services/plan_validator.md): Inspects paths during pre-flight validation.
- [Composition Root](/src/teddy_executor/container.py): Constructs the adapter with the edit simulator, the root directory, and the read cap.

## Dependencies
- [`IEditSimulator`](../../core/ports/inbound/edit_simulator.md): Applies FIND/REPLACE edits during `edit_file`.
- **`filesystem_helpers`** (`teddy_executor.adapters.outbound.filesystem_helpers`): Loads the ignore spec and walks the tree recursively.
- **`truncate_lines`** (`teddy_executor.core.utils.string`): Applies the head cap on `read_file`.

## Class Invariants
- `root_containment`: Every relative path resolves against the project root; leading slashes and Windows drive letters are stripped before joining.
- `exclusive_create`: `create_file` uses exclusive mode (`x`) unless `overwrite` is set, and re-raises a domain `FileAlreadyExistsError` on collision.
- `newline_deterministic_writes`: `write_file`, `create_file`, `edit_file`, and `open_file_for_append` use `newline=""`, so content is emitted verbatim on every OS.
- `head_truncation`: `read_file` truncates at the head to `max_read_lines` (default `1000`); `read_raw_file` and `read_files_in_vault` bypass the cap.
- `binary_passthrough`: `read_file_bytes` neither decodes nor truncates, so a binary payload reaches its caller byte-for-byte.
- `binary_text_read_translated`: A non-UTF-8 payload on the text path raises `BinaryFileError` naming the path rather than leaking a raw `UnicodeDecodeError`, so a binary read through `read_file`/`read_raw_file` surfaces as a task-level `TeddyError`.
- `lazy_ignore_spec`: The ignore specification and the resolved root are computed once and cached on the instance.

## Inbound Ports
None — this is an outbound (driven) adapter.

## Outbound Ports
- **`IFileSystemManager`**: The driven contract implemented by this adapter. See the [IFileSystemManager design](../../core/ports/outbound/file_system_manager.md).

## Data Contracts
- **`EditPair`** (`TypedDict`): `find: str`, `replace: str`, `match_all: bool`.
- **`edit_file` return:** `list[float]` — the per-edit similarity scores.
- **`read_files_in_vault` return:** `dict[str, str | None]`, where `None` marks a missing file.
- **`read_file_bytes` return:** the file's exact bytes, undecoded and uncapped.
- **`BinaryFileError`** (`teddy_executor.core.domain.models.exceptions`): A `TeddyError` raised when a text read meets a non-UTF-8 payload, carrying the offending `path`.
- **`FileAlreadyExistsError`** (`teddy_executor.core.domain.models.exceptions`): Raised on file collision when overwrite is unset.
- **`SearchTextNotFoundError`** (`teddy_executor.core.domain.models.exceptions`): Propagated from simulator on missing edit find block.
- **`MultipleMatchesFoundError`** (`teddy_executor.core.domain.models.exceptions`): Propagated from simulator on ambiguous edit match.
- **Configuration key:** `max_read_lines` sets the default read cap (`1000`).

## Operations

### `create_file(path, content, overwrite=False) -> None`
- **Preconditions:** `path` resolves inside the project root.
- **Postconditions:** Creates the file and its parent directories, writing the content verbatim with LF preserved.
- **Exceptions:**
  - `FileAlreadyExistsError`: File exists and `overwrite` is unset.
  - `OSError`: Underlying filesystem I/O failure.

### `read_file(path) -> str` and `read_raw_file(path) -> str`
- **Preconditions:** `path` resolves inside the project root.
- **Postconditions:** `read_file` returns head-truncated content; `read_raw_file` returns the full content.
- **Exceptions:**
  - `FileNotFoundError`: No file exists at `path`.
  - `BinaryFileError`: The payload is not valid UTF-8; the error names the path rather than leaking a `UnicodeDecodeError`.

### `read_file_bytes(path) -> bytes`
- **Preconditions:** `path` resolves inside the project root.
- **Postconditions:** Returns the file's exact bytes with no UTF-8 decoding and no line cap, so a PDF payload survives intact.
- **Exceptions:**
  - `FileNotFoundError`: No file exists at `path`.
  - `IOError`: The read failed for any other reason, with the path in the message.

### `write_file(path, content) -> None`
- **Postconditions:** Upserts the file with LF-verbatim content.

### `edit_file(path, edits, similarity_threshold=DEFAULT_SIMILARITY_THRESHOLD, match_all=False) -> list[float]`
- **Preconditions:** The file exists and each edit carries a `find` block.
- **Postconditions:** Rewrites the file through the injected `IEditSimulator`, writes the simulated content verbatim, and returns the similarity scores.
- **Exceptions:**
  - `SearchTextNotFoundError`: Propagated from `IEditSimulator` when find block fails threshold.
  - `MultipleMatchesFoundError`: Propagated from `IEditSimulator` on ambiguous candidate matches.

### `read_files_in_vault(paths) -> dict[str, str | None]`
- **Postconditions:** Returns the full content per path, or `None` for a missing file.

### `create_directory_exclusive(path) -> bool`
- **Postconditions:** Creates the directory atomically and returns `True`; returns `False` when the directory already exists. Any other error propagates.

### `move_path(old_path, new_path) -> None`
- **Preconditions:** `old_path` resolves inside the project root and exists.
- **Postconditions:** Creates any missing parent directories of the destination, then performs one `shutil.move`, so a file move and a directory move share a single code path.
- **Exceptions:**
  - `FileNotFoundError`: Nothing exists at `old_path`.
  - `FileExistsError`: Anything already exists at `new_path`.

### `remove_path(path, recursive=False) -> None`
- **Preconditions:** `path` resolves inside the project root and exists.
- **Postconditions:** Unlinks a file, removes an empty directory, or removes a whole subtree when `recursive` is `True`. The walk deliberately bypasses the ignore specification, because ignore rules describe what context assembly skips rather than what an explicit removal must spare.
- **Exceptions:**
  - `FileNotFoundError`: Nothing exists at `path`.
  - `OSError`: `path` is a non-empty directory and `recursive` is `False`.

### Other operations
`path_exists`, `is_dir`, `list_directory`, `list_directory_recursive`, `create_directory`, `get_mtime`, `get_context_paths`, and `resolve_paths_from_files` complete the port surface.
