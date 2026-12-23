"""Dictionary-backed configuration fakes shared by session and pruning tests.

A heuristic reads settings through ``IConfigService``; a dictionary-backed
port lets a test name exactly the settings it arms, with no autospec mock and
no file system. The port contract lives in
``core/ports/outbound/config_service.py``.
"""

from collections.abc import Mapping
from typing import Any

from teddy_executor.core.ports.outbound.config_service import IConfigService


class InMemoryConfigService(IConfigService):
    """A dictionary-backed configuration port, so a test names its settings."""

    def __init__(self, settings: Mapping[str, Any]):
        self._settings = dict(settings)

    def get_config_path(self) -> str:
        return ".teddy/config.yaml"

    def get_setting(self, key: str, default: Any = None) -> Any:
        return self._settings.get(key, default)

    def set_setting(self, key: str, value: Any) -> None:
        self._settings[key] = value

    def set_env_variable(self, name: str, value: str) -> None:
        self._settings[f"env:{name}"] = value
