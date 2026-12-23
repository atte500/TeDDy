"""Tracer-bullet acceptance test: an image rejection degrades to a text turn.

A routing provider that will not serve image input returns a 404 while the
request carries an image part. The real adapter turns that into a rejection
candidate before hydration can intercept it, the real planning service strips
the image and retries once, and the turn completes as text with the digest
recorded for the model — no raw library exception reaches the caller.

This is the wiring proof: it drives the REAL ``LiteLLMAdapter`` and the REAL
``PlanningService`` together over the scripted reject-then-succeed provider, so
the boundary between the two is exercised as one end-to-end path rather than in
isolation.
"""

from __future__ import annotations

import hashlib
from typing import Any, Dict

from teddy_executor.adapters.outbound.litellm_adapter import LiteLLMAdapter
from teddy_executor.core.domain.models.planning_ports import PlanningPorts
from teddy_executor.core.domain.models.project_context import (
    ImageAttachment,
    ProjectContext,
)
from teddy_executor.core.services.planning_service import PlanningService
from teddy_executor.core.utils.images import (
    image_reference_line,
    image_unsupported_line,
)
from tests.harness.setup.content_parts import assert_no_image_parts
from tests.harness.setup.litellm_doubles import ImageRejectingLitellmProvider
from tests.harness.setup.png_fixture import build_minimal_png

TURN_DIR = ".teddy/sessions/20260101_120000-demo/02"
IMAGE_PATH = "assets/banner.png"
HEADER = "HEADER"
MODEL = "openrouter/deepseek/deepseek-chat-v3.1"


def _attachment(png: bytes) -> ImageAttachment:
    return ImageAttachment(
        path=IMAGE_PATH,
        media_type="image/png",
        width=4,
        height=3,
        byte_size=len(png),
        digest="sha256:" + hashlib.sha256(png).hexdigest(),
    )


def _content(attachment: ImageAttachment) -> str:
    return f"### [{IMAGE_PATH}](/{IMAGE_PATH})\n{image_reference_line(attachment)}"


def test_an_image_rejection_completes_as_a_text_turn_with_the_digest_recorded(  # noqa: PLR0913 - the fixtures are the whole turn's wiring
    mock_context_service,
    mock_fs,
    mock_prompt_manager,
    mock_user_interactor,
    mock_config,
    mock_session_manager,
):
    png = build_minimal_png(width=4, height=3)
    attachment = _attachment(png)
    content = _content(attachment)
    mock_context_service.get_context.return_value = ProjectContext(
        header=HEADER, content=content, attachments=[attachment]
    )
    mock_fs.read_file_bytes.return_value = png
    meta: Dict[str, Any] = {"cumulative_cost": 0.0, "model_override": MODEL}
    mock_prompt_manager.resolve_agent_metadata.return_value = (
        "developer",
        meta,
        "meta.yaml",
    )
    mock_prompt_manager.resolve_message.return_value = "describe the banner"
    mock_prompt_manager.fetch_system_prompt.return_value = ""
    mock_prompt_manager.log_telemetry.return_value = 0.0

    provider = ImageRejectingLitellmProvider()
    adapter = LiteLLMAdapter(config_service=mock_config, _litellm_provider=provider)
    service = PlanningService(
        ports=PlanningPorts(
            context=mock_context_service,
            llm=adapter,
            fs=mock_fs,
            config=mock_config,
            prompts=mock_prompt_manager,
            ui=mock_user_interactor,
            session_manager=mock_session_manager,
        )
    )

    # Act: the turn runs through the real adapter and real planning service.
    service.generate_plan(
        user_message="describe the banner",
        turn_dir=TURN_DIR,
        context_files={"Resources": [IMAGE_PATH]},
    )

    # Two completions: the image-bearing request, then the stripped confirmation.
    assert len(provider.completion_calls) == 2
    assert_no_image_parts(provider.completion_calls[-1]["messages"])

    # The turn completed as text and recorded the refused digest for the model.
    assert meta["images_unsupported"] == {MODEL: [attachment.digest]}

    # The written input.md and plan.md prove a completed text turn.
    input_writes = [
        call for call in mock_fs.write_file.call_args_list if "input.md" in call[0][0]
    ]
    assert image_unsupported_line(MODEL) in input_writes[-1][0][1]
    assert any("plan.md" in call[0][0] for call in mock_fs.write_file.call_args_list), (
        "the completed turn must write plan.md"
    )
