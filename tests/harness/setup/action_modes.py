"""Shared harness for seeding action-mode configuration into a temp workspace.

Acceptance tests for ``--mode`` need a real ``.teddy/config.yaml`` whose
``modes``/``default_mode`` entries the real adapter reads. This module keeps
that writer in one place so those tests seed configuration the same way.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping, Optional, Sequence

import yaml


def write_action_modes_config(
    workspace: Path,
    *,
    modes: Optional[Mapping[str, Sequence[str]]] = None,
    default_mode: Optional[str] = None,
) -> Path:
    """Seed ``modes`` and/or ``default_mode`` into the workspace config.

    Only the supplied keys are written, preserving any other keys already in
    the file. ``YamlConfigAdapter`` merges this partial user config over the
    bundled defaults, so omitted built-in modes stay intact.
    """
    assert modes is not None or default_mode is not None, (
        "write_action_modes_config needs at least one of 'modes' or 'default_mode'"
    )

    teddy_dir = workspace / ".teddy"
    teddy_dir.mkdir(exist_ok=True)
    config_path = teddy_dir / "config.yaml"

    payload: dict[str, Any] = {}
    if config_path.exists():
        loaded = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        assert loaded is None or isinstance(loaded, dict), (
            "existing .teddy/config.yaml must be a mapping"
        )
        payload = dict(loaded or {})

    if modes is not None:
        seeded_modes: dict[str, Any] = dict(payload.get("modes") or {})
        for name, actions in modes.items():
            seeded_modes[name] = {"actions": list(actions)}
        payload["modes"] = seeded_modes

    if default_mode is not None:
        payload["default_mode"] = default_mode

    config_path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
    return config_path
