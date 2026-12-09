"""Unit tests: turn-meta load/save seam on SessionService.

Drives the non-breaking seam expansion exposing repository-backed
turn-meta persistence as public methods on `SessionService`, so core
consumers (e.g., the pipeline MESSAGE suppression path) persist metadata
via Constructor-Injected dependencies without hand-rolled yaml handling
or direct repository access. The public API is symmetric (both methods
take the turn directory); the filename asymmetry of the underlying
repository contract stays encapsulated behind the seam.
"""

from datetime import datetime, timezone
from typing import cast
from unittest.mock import Mock

import pytest

from teddy_executor.core.ports.inbound.init import IInitUseCase
from teddy_executor.core.ports.outbound.config_service import IConfigService
from teddy_executor.core.ports.outbound.file_system_manager import IFileSystemManager
from teddy_executor.core.ports.outbound.prompt_manager import IPromptManager
from teddy_executor.core.ports.outbound.session_repository import ISessionRepository
from teddy_executor.core.ports.outbound.time_service import ITimeService
from teddy_executor.core.services.session_repository import SessionRepository
from teddy_executor.core.services.session_service import SessionService


class InMemoryFileSystem:
    """Minimal dict-backed IFileSystemManager fake (scoped to file I/O)."""

    def __init__(self) -> None:
        self._files: dict[str, str] = {}

    def path_exists(self, path: str) -> bool:
        return path in self._files

    def read_file(self, path: str) -> str:
        return self._files[path]

    def write_file(self, path: str, content: str) -> None:
        self._files[path] = content


TURN_DIR = ".teddy/sessions/20260417_120000-feature/01"


@pytest.fixture
def turn_repository() -> ISessionRepository:
    """A REAL SessionRepository over an in-memory filesystem fake.

    Using the real repository keeps the seam test end-to-end honest for
    the meta surface (true yaml round-trip) while remaining in-memory.
    SessionRepository IS an ISessionRepository, so the repository
    Constructor Injection is Mypy-clean; the filesystem fake satisfies
    the wide IFileSystemManager protocol via an explicit cast at
    construction (it deliberately implements only the file-I/O surface
    the meta load/save path exercises).
    """
    fs = cast(IFileSystemManager, InMemoryFileSystem())
    return SessionRepository(fs)


@pytest.fixture
def service(turn_repository: ISessionRepository) -> SessionService:
    """SessionService with the repository Constructor-Injected.

    The remaining constructor dependencies are inert for the turn-meta
    surface under test and are therefore strictly spec-bound mocks (no
    bare MagicMock; no behavior is asserted against them). The time service
    is pinned to a deterministic instant so the persisted metadata is stable.
    """
    clock = Mock(spec=ITimeService)
    clock.now_utc.return_value = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return SessionService(
        file_system_manager=Mock(spec=IFileSystemManager),
        repository=turn_repository,
        time_service=clock,
        prompt_manager=Mock(spec=IPromptManager),
        init_service=Mock(spec=IInitUseCase),
        config_service=Mock(spec=IConfigService),
    )


def test_save_turn_meta_persists_through_injected_repository(
    service: SessionService, turn_repository: ISessionRepository
) -> None:
    # Arrange
    meta = {"agent_name": "assistant", "turn_cost": 0.5}

    # Act
    service.save_turn_meta(TURN_DIR, meta)

    # Assert: readable through the raw repository contract (same file)
    assert turn_repository.load_meta(TURN_DIR) == meta


def test_load_turn_meta_reads_through_injected_repository(
    service: SessionService, turn_repository: ISessionRepository
) -> None:
    # Arrange
    turn_repository.save_meta(f"{TURN_DIR}/meta.yaml", {"agent_name": "assistant"})

    # Act
    loaded = service.load_turn_meta(TURN_DIR)

    # Assert
    assert loaded == {"agent_name": "assistant"}


def test_awaiting_reply_flag_round_trips_through_service_seam(
    service: SessionService,
) -> None:
    # Arrange: the exact consumer scenario of the pipeline suppression path
    meta = {"agent_name": "assistant"}

    # Act
    service.save_turn_meta(TURN_DIR, {**meta, "awaiting_reply": True})
    loaded = service.load_turn_meta(TURN_DIR)

    # Assert
    assert loaded["awaiting_reply"] is True


def test_next_turn_meta_keeps_overrides_and_drops_the_api_key(
    service: SessionService, turn_repository: ISessionRepository
) -> None:
    # Arrange: a legacy turn whose meta still carries a plaintext key
    current_meta = {
        "turn_id": "01",
        "agent_name": "developer",
        "cumulative_cost": 0.5,
        "model": "openrouter/~deepseek/deepseek-flash-latest:nitro",
        "actual_model": "deepseek-flash-serving",
        "provider": "openrouter",
        "api_key": "sk-legacy-value",  # pragma: allowlist secret
    }

    # Act
    service._persist_next_meta(TURN_DIR, "02", current_meta, 0.25)

    # Assert: display overrides survive, the key never propagates
    persisted = turn_repository.load_meta(TURN_DIR)
    assert persisted["model"] == "openrouter/~deepseek/deepseek-flash-latest:nitro"
    assert persisted["actual_model"] == "deepseek-flash-serving"
    assert persisted["provider"] == "openrouter"
    assert persisted["parent_turn_id"] == "01"
    assert "api_key" not in persisted


# --- model_override metadata separation (Core deliverable) ---


def test_initialize_meta_records_model_override_for_explicit_flag(service):
    """A ``--model`` flag seeds ``model_override`` as the resolution input."""
    from teddy_executor.core.domain.models.session import SessionOptions

    meta = service._initialize_meta_data(
        SessionOptions(name="s", agent_name="developer", model="flag/model")
    )

    assert meta["model_override"] == "flag/model"


def test_initialize_meta_omits_model_override_without_flag(service):
    """A session without an explicit flag carries no ``model_override``."""
    from teddy_executor.core.domain.models.session import SessionOptions

    meta = service._initialize_meta_data(
        SessionOptions(name="s", agent_name="developer")
    )

    assert "model_override" not in meta


def test_next_turn_meta_carries_model_override(service, turn_repository):
    """The explicit override is carried so every turn of the session uses it."""
    current_meta = {
        "turn_id": "01",
        "agent_name": "developer",
        "cumulative_cost": 0.0,
        "model": "persona/model",
        "model_override": "flag/model",
        "actual_model": "served-model",
    }

    service._persist_next_meta(TURN_DIR, "02", current_meta, 0.0)

    persisted = turn_repository.load_meta(TURN_DIR)
    assert persisted["model_override"] == "flag/model"
    assert persisted["model"] == "persona/model"


# --- provider cache accounting accumulation (Core deliverable) ---


def test_next_turn_meta_accumulates_provider_usage(service, turn_repository):
    """Each completed turn's usage joins the running cumulative total."""
    current_meta = {
        "turn_id": "01",
        "agent_name": "developer",
        "cumulative_cost": 0.5,
        "cumulative_prompt_tokens": 1000,
        "cumulative_cached_tokens": 600,
        "prompt_tokens": 500,
        "cached_tokens": 100,
    }

    service._persist_next_meta(TURN_DIR, "02", current_meta, 0.1)

    persisted = turn_repository.load_meta(TURN_DIR)
    assert persisted["cumulative_prompt_tokens"] == 1500
    assert persisted["cumulative_cached_tokens"] == 700
    assert isinstance(persisted["cumulative_prompt_tokens"], int)
    assert isinstance(persisted["cumulative_cached_tokens"], int)


def test_next_turn_meta_seeds_counters_from_the_first_turn(service, turn_repository):
    """Turn 1 carries no cumulative pair, so its own usage becomes the total."""
    current_meta = {
        "turn_id": "01",
        "agent_name": "developer",
        "cumulative_cost": 0.0,
        "prompt_tokens": 1234,
        "cached_tokens": 0,
    }

    service._persist_next_meta(TURN_DIR, "02", current_meta, 0.0)

    persisted = turn_repository.load_meta(TURN_DIR)
    assert persisted["cumulative_prompt_tokens"] == 1234
    assert persisted["cumulative_cached_tokens"] == 0


def test_next_turn_meta_carries_counters_when_turn_usage_is_absent(
    service, turn_repository
):
    """A provider that reports nothing adds zero without resetting the total."""
    current_meta = {
        "turn_id": "01",
        "agent_name": "developer",
        "cumulative_cost": 0.0,
        "cumulative_prompt_tokens": 1000,
        "cumulative_cached_tokens": 600,
    }

    service._persist_next_meta(TURN_DIR, "02", current_meta, 0.0)

    persisted = turn_repository.load_meta(TURN_DIR)
    assert persisted["cumulative_prompt_tokens"] == 1000
    assert persisted["cumulative_cached_tokens"] == 600


def test_next_turn_meta_drops_unusable_usage_without_resetting_the_total(
    service, turn_repository
):
    """A junk contribution counts as zero; a numeric string is coerced."""
    current_meta = {
        "turn_id": "01",
        "agent_name": "developer",
        "cumulative_cost": 0.0,
        "cumulative_prompt_tokens": 800,
        "cumulative_cached_tokens": "40",
        "prompt_tokens": "not-a-number",
        "cached_tokens": 20,
    }

    service._persist_next_meta(TURN_DIR, "02", current_meta, 0.0)

    persisted = turn_repository.load_meta(TURN_DIR)
    assert persisted["cumulative_prompt_tokens"] == 800
    assert persisted["cumulative_cached_tokens"] == 60


def test_initialize_meta_seeds_zeroed_usage_counters(service):
    """Turn 1 starts with a complete, zeroed usage schema."""
    from teddy_executor.core.domain.models.session import SessionOptions

    meta = service._initialize_meta_data(
        SessionOptions(name="s", agent_name="developer")
    )

    assert meta["prompt_tokens"] == 0
    assert meta["cached_tokens"] == 0
    assert meta["cumulative_prompt_tokens"] == 0
    assert meta["cumulative_cached_tokens"] == 0


# --- image-input degradation fact carry-forward (Core deliverable) ---


def test_next_turn_meta_carries_recorded_image_unsupported_models(
    service, turn_repository
):
    """A model recorded as rejecting images stays recorded for the session."""
    current_meta = {
        "turn_id": "01",
        "agent_name": "developer",
        "cumulative_cost": 0.0,
        "images_unsupported": ["text-only-model"],
    }

    service._persist_next_meta(TURN_DIR, "02", current_meta, 0.0)

    persisted = turn_repository.load_meta(TURN_DIR)
    assert persisted["images_unsupported"] == ["text-only-model"]


def test_next_turn_meta_omits_images_unsupported_when_absent(service, turn_repository):
    """A session that never degraded carries no empty degradation list."""
    current_meta = {
        "turn_id": "01",
        "agent_name": "developer",
        "cumulative_cost": 0.0,
    }

    service._persist_next_meta(TURN_DIR, "02", current_meta, 0.0)

    persisted = turn_repository.load_meta(TURN_DIR)
    assert "images_unsupported" not in persisted
