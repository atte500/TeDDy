"""The budget guard compares the family-aware image estimate, not the flat charge.

``litellm.token_counter`` charges a flat 85 per image part for every geometry, so
an image a provider bills near a thousand could slip under a ceiling text cannot.
The planning phase corrects the counted total — subtracting that flat charge per
attachment and adding the provider-family estimate — before the figure is
displayed and checked, so the reviewer's per-image count and the guardrail total
resolve to the same number.
"""

from __future__ import annotations

import pytest

from teddy_executor.core.domain.models.exceptions import ConfigurationError
from teddy_executor.core.domain.models.planning_ports import PlanningPorts
from teddy_executor.core.domain.models.project_context import (
    ImageAttachment,
    ProjectContext,
)
from teddy_executor.core.services.planning_service import PlanningService
from teddy_executor.core.utils.image_tokens import (
    FLAT_PER_IMAGE_TOKENS,
    estimate_image_tokens,
)
from tests.harness.setup.png_fixture import build_minimal_png

TURN_DIR = "turns/01"
IMAGE_PATH = "artifacts/shop-open.png"
MODEL = "gpt-4o"


def _attachment(width: int, height: int) -> ImageAttachment:
    return ImageAttachment(
        path=IMAGE_PATH,
        media_type="image/png",
        width=width,
        height=height,
        byte_size=1,
        digest="sha256:00",
    )


@pytest.fixture
def service(  # noqa: PLR0913 - the fixtures are the whole turn's wiring
    mock_llm_client,
    mock_context_service,
    mock_fs,
    mock_prompt_manager,
    mock_user_interactor,
    mock_config,
    mock_session_manager,
):
    return PlanningService(
        ports=PlanningPorts(
            context=mock_context_service,
            llm=mock_llm_client,
            fs=mock_fs,
            config=mock_config,
            prompts=mock_prompt_manager,
            ui=mock_user_interactor,
            session_manager=mock_session_manager,
        )
    )


def _arrange(
    mock_llm_client, mock_context_service, mock_fs, mock_prompt_manager
) -> None:
    attachment = _attachment(1024, 1024)
    mock_context_service.get_context.return_value = ProjectContext(
        header="HEADER", content="body", scoped_paths={}, attachments=[attachment]
    )
    # The bytes ride into the request through ``to_data_url``; their content is
    # incidental, only the attachment geometry drives the estimate.
    mock_fs.read_file_bytes.return_value = build_minimal_png()
    mock_prompt_manager.resolve_message.return_value = "describe it"
    mock_prompt_manager.resolve_agent_metadata.return_value = (
        "developer",
        {"cumulative_cost": 0.0, "model_override": MODEL},
        "meta.yaml",
    )
    mock_prompt_manager.fetch_system_prompt.return_value = "system-prompt"
    mock_prompt_manager.log_telemetry.return_value = 0.0
    mock_llm_client.validate_config.return_value = []
    mock_llm_client.supports_pricing.return_value = False


def test_the_budget_guard_counts_the_family_estimate_not_the_flat_charge(
    service, mock_llm_client, mock_context_service, mock_fs, mock_prompt_manager
):
    """A flat-charged image is budgeted at its family estimate, not at 85."""
    _arrange(mock_llm_client, mock_context_service, mock_fs, mock_prompt_manager)
    estimate = estimate_image_tokens(MODEL, 1024, 1024)
    raw_count = 400
    window = 1000
    corrected = raw_count - FLAT_PER_IMAGE_TOKENS + estimate
    # The raw count (which includes litellm's flat 85) sits under the window;
    # only the corrected total exceeds it, so the raise proves the correction runs.
    mock_llm_client.get_token_count.return_value = raw_count
    mock_llm_client.get_context_window.return_value = window
    assert raw_count <= window < corrected

    with pytest.raises(ConfigurationError) as excinfo:
        service.generate_plan(
            user_message="describe it", turn_dir=TURN_DIR, context_files={}
        )

    assert str(corrected) in str(excinfo.value)
    mock_llm_client.get_completion.assert_not_called()
