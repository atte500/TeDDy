"""The ``read.image_detail`` knob rides inside the ``image_url`` object.

``detail`` is an image-request field, not a completion-level parameter, so it
belongs inside the ``image_url`` object and only for the portable ``low``/``high``
values. An unset knob omits the key entirely, preserving the current request
shape for every existing caller.
"""

from __future__ import annotations

from typing import Any, Dict, List

from teddy_executor.core.domain.models.project_context import (
    ImageAttachment,
    ProjectContext,
)
from teddy_executor.core.ports.inbound.planning_use_case import IPlanningUseCase
from teddy_executor.core.utils.images import image_digest
from tests.harness.setup.png_fixture import build_minimal_png

URL = "https://example.com/iu/?file=.jpg"
TURN_DIR = ".teddy/sessions/20260101_120000-demo/02"
HEADER = "HEADER"
CONTENT = "CONTENT"


def _attachment(png: bytes) -> ImageAttachment:
    return ImageAttachment(
        path=URL,
        media_type="image/png",
        width=4,
        height=3,
        byte_size=len(png),
        digest=image_digest(png),
    )


def _arrange(mock_context_service, mock_prompt_manager, png: bytes) -> None:
    mock_context_service.get_context.return_value = ProjectContext(
        header=HEADER,
        content=CONTENT,
        attachments=[_attachment(png)],
        attachment_data={URL: png},
    )
    mock_prompt_manager.fetch_system_prompt.return_value = "SYSTEM PROMPT"
    mock_prompt_manager.log_telemetry.return_value = 0.0


def _image_url_object(messages: List[Dict[str, Any]]) -> Dict[str, Any]:
    user = next(m for m in reversed(messages) if m.get("role") == "user")
    content = user["content"]
    image_part = next(part for part in content if part.get("type") == "image_url")
    return image_part["image_url"]


def test_a_configured_detail_rides_inside_the_image_url_object(  # noqa: PLR0913 - the fixtures are the whole turn's wiring
    container,
    fake_llm_client,
    mock_context_service,
    mock_fs,
    mock_prompt_manager,
    mock_user_interactor,
    mock_config,
    mock_session_manager,
):
    png = build_minimal_png(width=4, height=3)
    _arrange(mock_context_service, mock_prompt_manager, png)
    # Reuse the harness' config answers (the API key, the model) and override
    # only the knob under test, so this file never re-states the seed literal.
    harness_get_setting = mock_config.get_setting.side_effect
    mock_config.get_setting.side_effect = lambda key, default=None: (
        "low" if key == "read.image_detail" else harness_get_setting(key, default)
    )

    container.resolve(IPlanningUseCase).generate_plan(
        user_message="what does the image show?",
        turn_dir=TURN_DIR,
        context_files={"Resources": [URL]},
    )

    image_url = _image_url_object(fake_llm_client.completion_calls[-1]["messages"])
    assert image_url["detail"] == "low"


def test_an_unset_detail_omits_the_key(  # noqa: PLR0913 - the fixtures are the whole turn's wiring
    container,
    fake_llm_client,
    mock_context_service,
    mock_fs,
    mock_prompt_manager,
    mock_user_interactor,
    mock_config,
    mock_session_manager,
):
    png = build_minimal_png(width=4, height=3)
    _arrange(mock_context_service, mock_prompt_manager, png)

    container.resolve(IPlanningUseCase).generate_plan(
        user_message="what does the image show?",
        turn_dir=TURN_DIR,
        context_files={"Resources": [URL]},
    )

    image_url = _image_url_object(fake_llm_client.completion_calls[-1]["messages"])
    assert "detail" not in image_url
