"""Probe: does an EDIT action targeting a directory escape the validation pass?

`EditActionValidator.validate` proves the path exists and then calls
`read_raw_file` outside the `try` block that converts failures into
`ValidationError`s. This probe drives the real rule against a real adapter over
a real directory to see whether the adapter's IOError escapes `validate()`
instead of arriving as a structured error.

Exit code 1 means the sibling defect is confirmed.
Exit code 0 means the EDIT rule returned a structured result instead.

Run with:
    uv run python spikes/debug/read-directory-validation/02-edit-directory-validation-probe.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from typing import Any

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
from teddy_executor.core.services.validation_rules.edit import (  # noqa: E402
    EditActionValidator,
)

DIRECTORY_NAME = "spike-directory"


class DefaultOnlyConfig:
    """Answers the single setting the EDIT rule reads; nothing else is used."""

    def get_setting(self, key: str, default: Any = None) -> Any:
        return default


def main() -> int:
    with tempfile.TemporaryDirectory() as workspace:
        root = Path(workspace)
        (root / DIRECTORY_NAME).mkdir()

        file_system = LocalFileSystemAdapter(
            edit_simulator=EditSimulator(), root_dir=str(root)
        )
        validator = EditActionValidator(
            file_system_manager=file_system,
            config_service=DefaultOnlyConfig(),
        )
        action = ActionData(
            type=ActionType.EDIT.value,
            params={
                "path": DIRECTORY_NAME,
                "edits": [{"find": "old", "replace": "new"}],
            },
            description="Edit a directory as if it were a file.",
        )

        try:
            errors = validator.validate(action)
        except Exception as exc:  # the probe reports whatever escapes validate
            print(f"escaped validate(): {type(exc).__name__}: {exc}")
            print("SIBLING DEFECT CONFIRMED: EDIT on a directory raises out of validation")
            return 1

        print(f"validation errors: {len(errors)}")
        for error in errors:
            print(f"  - {error.message}")
        print("SIBLING DEFECT NOT REPRODUCED: the EDIT rule returned a structured result")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
