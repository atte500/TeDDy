"""Tracer-bullet acceptance test for image transport at the generation seam.

A plan that reads an image is answered by a request that carries the image as
a part placed directly after a label naming it. Context assembly — which
collects the attachments in render order — is exercised by the later Core
deliverable; here the context is a fixed DTO instance, so the assertion pins
exactly the interleaving the generation seam owns and stays valid as the
neighbouring layers fill in. The expected label is derived from the shared
``image_request_label`` formatter, so the test never re-states its format.
"""

from __future__ import annotations

import hashlib

from teddy_executor.core.domain.models.project_context import (
    ImageAttachment,
    ProjectContext,
)
from teddy_executor.core.ports.inbound.planning_use_case import IPlanningUseCase
from teddy_executor.core.utils.images import image_request_label
from tests.harness.setup.content_parts import (
    ImagePart,
    TextPart,
    assert_content_parts,
)
from tests.harness.setup.png_fixture import build_minimal_png

TURN_DIR = ".teddy/sessions/20260101_120000-demo/02"
IMAGE_PATH = "artifacts/shop-open.png"
HEADER = "HEADER"
CONTENT = "CONTENT"


def _attachment(png: bytes) -> ImageAttachment:
    return ImageAttachment(
        path=IMAGE_PATH,
        media_type="image/png",
        width=4,
        height=3,
        byte_size=len(png),
        digest="sha256:" + hashlib.sha256(png).hexdigest(),
    )


def test_the_request_carries_the_image_directly_after_a_label_naming_it(  # noqa: PLR0913 (the fixtures are the whole turn's wiring)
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
    attachment = _attachment(png)
    mock_context_service.get_context.return_value = ProjectContext(
        header=HEADER, content=CONTENT, attachments=[attachment]
    )
    mock_fs.read_file_bytes.return_value = png
    mock_prompt_manager.fetch_system_prompt.return_value = "SYSTEM PROMPT"
    mock_prompt_manager.log_telemetry.return_value = 0.0

    container.resolve(IPlanningUseCase).generate_plan(
        user_message="describe the screenshot",
        turn_dir=TURN_DIR,
        context_files={"Resources": [IMAGE_PATH]},
    )

    recorded = fake_llm_client.completion_calls[-1]["messages"]
    assert_content_parts(
        recorded,
        [
            TextPart(f"{HEADER}\n{CONTENT}"),
            TextPart(image_request_label(attachment)),
            ImagePart(media_type="image/png", data=png),
        ],
    )
