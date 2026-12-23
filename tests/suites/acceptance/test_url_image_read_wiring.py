"""Tracer-bullet acceptance test for reading an image hosted at a URL.

An image URL read in a prior turn is carried into the next turn's request as an
image part placed directly after a label naming the URL. The URL's bytes cannot
be read from disk, so they ride on ``ProjectContext.attachment_data`` populated
during assembly; context assembly itself — which fetches, sniffs, and collects a
remote image — is proven by the Core and Adapter deliverables, so here the
context is a fixed DTO instance and the assertion pins exactly the generation
seam this deliverable owns.
"""

from __future__ import annotations

from teddy_executor.core.domain.models.project_context import (
    ImageAttachment,
    ProjectContext,
)
from teddy_executor.core.ports.inbound.planning_use_case import IPlanningUseCase
from teddy_executor.core.utils.images import image_digest, image_request_label
from tests.harness.setup.content_parts import (
    ImagePart,
    TextPart,
    assert_content_parts,
)
from tests.harness.setup.png_fixture import build_minimal_png

URL = "https://example.com/iu/?file=.jpg"
TURN_DIR = ".teddy/sessions/20260101_120000-demo/02"
HEADER = "HEADER"
CONTENT = "CONTENT"


def test_a_url_image_rides_from_attachment_data_as_a_labelled_image_part(  # noqa: PLR0913 - the fixtures are the whole turn's wiring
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
    attachment = ImageAttachment(
        path=URL,
        media_type="image/png",
        width=4,
        height=3,
        byte_size=len(png),
        digest=image_digest(png),
    )
    # The URL's bytes exist only in the byte map; read_file_bytes cannot resolve
    # a URL, so the request builder must read them from attachment_data.
    mock_context_service.get_context.return_value = ProjectContext(
        header=HEADER,
        content=CONTENT,
        attachments=[attachment],
        attachment_data={URL: png},
    )
    mock_prompt_manager.fetch_system_prompt.return_value = "SYSTEM PROMPT"
    mock_prompt_manager.log_telemetry.return_value = 0.0

    container.resolve(IPlanningUseCase).generate_plan(
        user_message="what does the image show?",
        turn_dir=TURN_DIR,
        context_files={"Resources": [URL]},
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
