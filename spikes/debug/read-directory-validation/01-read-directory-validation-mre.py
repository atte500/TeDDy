"""MRE: a READ action targeting a directory passes pre-flight validation.

Reported symptom: a plan step `### READ:` whose resource is an existing
directory is accepted by plan validation and fails only during execution
with `[Errno 21] Is a directory`.

Exit code 1 means the bug is present (validation accepted the directory).
Exit code 0 means validation rejected it before execution.

Run with:
    uv run python spikes/debug/read-directory-validation/01-read-directory-validation-mre.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

SRC = Path(__file__).resolve().parents[3] / "src"
sys.path.insert(0, str(SRC))

from teddy_executor.adapters.outbound.local_file_system_adapter import (  # noqa: E402
    LocalFileSystemAdapter,
)
from teddy_executor.core.domain.models.plan import (  # noqa: E402
    ActionData,
    ActionType,
)
from teddy_executor.core.services.edit_simulator import EditSimulator  # noqa: E402

# The same script drives both sides of the proof: the production rule by
# default, and the sandbox replica when TEDDY_MRE_REPLICA=1.
if os.environ.get("TEDDY_MRE_REPLICA") == "1":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from replica_filesystem import ReadActionValidator  # noqa: E402
else:
    from teddy_executor.core.services.validation_rules.filesystem import (  # noqa: E402
        ReadActionValidator,
    )

DIRECTORY_NAME = "spike-directory"


def main() -> int:
    print(f"validator module: {ReadActionValidator.__module__}")
    with tempfile.TemporaryDirectory() as workspace:
        root = Path(workspace)
        (root / DIRECTORY_NAME).mkdir()

        file_system = LocalFileSystemAdapter(
            edit_simulator=EditSimulator(), root_dir=str(root)
        )
        validator = ReadActionValidator(file_system_manager=file_system)
        action = ActionData(
            type=ActionType.READ.value,
            params={"resource": DIRECTORY_NAME},
            description="Read a directory as if it were a file.",
        )

        errors = validator.validate(action)
        print(f"validation errors: {len(errors)}")
        for error in errors:
            print(f"  - {error.message}")

        execution_failure: str | None = None
        try:
            file_system.read_raw_file(DIRECTORY_NAME)
        except OSError as exc:
            execution_failure = str(exc)
        print(f"execution outcome: {execution_failure or 'content read'}")

        if errors:
            print("FIXED: validation rejected the directory before execution")
            return 0
        print("BUG REPRODUCED: validation accepted the directory")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
