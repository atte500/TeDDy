"""Degradation when the configured model cannot accept images.

A provider that rejects an image part must degrade the turn rather than end the
session: the rejecting model is recorded on the session, the affected entry is
rewritten to state the model cannot inspect images, and the generation retries
once without bytes. A later turn seeing the recorded model skips the image up
front, and a different model re-evaluates because the fact is keyed by model.
"""

from __future__ import annotations

import hashlib

import pytest

from teddy_executor.core.domain.models.exceptions import ImageRejectionCandidateError
from teddy_executor.core.domain.models.planning_ports import PlanningPorts
from teddy_executor.core.domain.models.project_context import (
    ImageAttachment,
    ProjectContext,
)
from teddy_executor.core.ports.outbound.llm_client import LlmApiError
from teddy_executor.core.services.planning_service import PlanningService
from teddy_executor.core.utils.images import (
    image_reference_line,
    image_request_label,
    image_unsupported_line,
)
from tests.harness.setup.content_parts import (
    ImagePart,
    TextPart,
    assert_content_parts,
)
from tests.harness.setup.png_fixture import build_minimal_png

TURN_DIR = "turns/01"
IMAGE_PATH = "artifacts/shop-open.png"
HEADER = "HEADER"
MODEL = "text-only-model"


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


@pytest.fixture
def service(  # noqa: PLR0913 - the fixtures are the whole turn's wiring
    fake_llm_client,
    mock_context_service,
    mock_fs,
    mock_prompt_manager,
    mock_user_interactor,
    mock_config,
    mock_session_manager,
):
    ports = PlanningPorts(
        context=mock_context_service,
        llm=fake_llm_client,
        fs=mock_fs,
        config=mock_config,
        prompts=mock_prompt_manager,
        ui=mock_user_interactor,
        session_manager=mock_session_manager,
    )
    return PlanningService(ports=ports)


def _arrange(
    mock_context_service,
    mock_fs,
    mock_prompt_manager,
    meta: dict,
) -> tuple[bytes, ImageAttachment]:
    png = build_minimal_png(width=4, height=3)
    attachment = _attachment(png)
    mock_context_service.get_context.return_value = ProjectContext(
        header=HEADER, content=_content(attachment), attachments=[attachment]
    )
    mock_fs.read_file_bytes.return_value = png
    mock_prompt_manager.resolve_message.return_value = "describe it"
    mock_prompt_manager.resolve_agent_metadata.return_value = (
        "developer",
        meta,
        "meta.yaml",
    )
    mock_prompt_manager.fetch_system_prompt.return_value = "system-prompt"
    mock_prompt_manager.log_telemetry.return_value = 0.0
    return png, attachment


def test_a_recorded_model_skips_the_image_without_retrying(
    service,
    fake_llm_client,
    mock_context_service,
    mock_fs,
    mock_prompt_manager,
):
    meta = {"cumulative_cost": 0.0, "model_override": MODEL}
    _, attachment = _arrange(mock_context_service, mock_fs, mock_prompt_manager, meta)
    meta["images_unsupported"] = {MODEL: [attachment.digest]}

    service.generate_plan(
        user_message="describe it", turn_dir=TURN_DIR, context_files={}
    )

    assert len(fake_llm_client.completion_calls) == 1
    content = fake_llm_client.completion_calls[0]["messages"][1]["content"]
    assert isinstance(content, str)
    assert image_unsupported_line(MODEL) in content
    assert "data:image" not in content


def test_a_different_model_re_evaluates_and_sends_the_image(
    service,
    fake_llm_client,
    mock_context_service,
    mock_fs,
    mock_prompt_manager,
):
    meta = {
        "cumulative_cost": 0.0,
        "model_override": "gpt-4o",
        "images_unsupported": {"some-other-model": ["sha256:another-image"]},
    }
    png, attachment = _arrange(mock_context_service, mock_fs, mock_prompt_manager, meta)

    service.generate_plan(
        user_message="describe it", turn_dir=TURN_DIR, context_files={}
    )

    assert len(fake_llm_client.completion_calls) == 1
    assert_content_parts(
        fake_llm_client.completion_calls[0]["messages"],
        [
            TextPart(f"{HEADER}\n{_content(attachment)}"),
            TextPart(image_request_label(attachment)),
            ImagePart(media_type="image/png", data=png),
        ],
    )


def test_a_candidate_strips_the_image_retries_and_records_the_digest(
    service,
    fake_llm_client,
    mock_context_service,
    mock_fs,
    mock_prompt_manager,
):
    meta = {"cumulative_cost": 0.0, "model_override": MODEL}
    png, attachment = _arrange(mock_context_service, mock_fs, mock_prompt_manager, meta)
    cause = RuntimeError("No endpoints found that support image input")
    fake_llm_client.enqueue_error(
        ImageRejectionCandidateError(MODEL, [attachment.digest], cause)
    )

    service.generate_plan(
        user_message="describe it", turn_dir=TURN_DIR, context_files={}
    )

    # The first request carried the image; the confirmation stripped it.
    assert len(fake_llm_client.completion_calls) == 2
    assert_content_parts(
        fake_llm_client.completion_calls[0]["messages"],
        [
            TextPart(f"{HEADER}\n{_content(attachment)}"),
            TextPart(image_request_label(attachment)),
            ImagePart(media_type="image/png", data=png),
        ],
    )
    retry_content = fake_llm_client.completion_calls[1]["messages"][1]["content"]
    assert isinstance(retry_content, str)
    assert "data:image" not in retry_content

    # Only a passing confirmation records the refused digest.
    assert meta["images_unsupported"] == {MODEL: [attachment.digest]}

    # The written input.md states the model cannot inspect the image.
    input_writes = [
        call for call in mock_fs.write_file.call_args_list if "input.md" in call[0][0]
    ]
    assert image_unsupported_line(MODEL) in input_writes[-1][0][1]
    assert image_reference_line(attachment) not in input_writes[-1][0][1]


def test_a_failed_confirmation_surfaces_its_own_failure(
    service,
    fake_llm_client,
    mock_context_service,
    mock_fs,
    mock_prompt_manager,
):
    meta = {"cumulative_cost": 0.0, "model_override": MODEL}
    _, attachment = _arrange(mock_context_service, mock_fs, mock_prompt_manager, meta)
    cause = RuntimeError("No endpoints found that support image input")
    retry_error = LlmApiError("confirmation still failed")
    fake_llm_client.enqueue_error(
        ImageRejectionCandidateError(MODEL, [attachment.digest], cause)
    )
    fake_llm_client.enqueue_error(retry_error)

    with pytest.raises(LlmApiError) as excinfo:
        service.generate_plan(
            user_message="describe it", turn_dir=TURN_DIR, context_files={}
        )

    # The confirmation's own failure surfaces instead of the superseded image
    # rejection: the retry carried no image, so its fault is reported as itself.
    assert excinfo.value is retry_error
    assert excinfo.value.__cause__ is not cause
    assert MODEL not in meta.get("images_unsupported", {})
    assert len(fake_llm_client.completion_calls) == 2


def test_only_the_recorded_digest_is_degraded_leaving_a_different_image(
    service,
    fake_llm_client,
    mock_context_service,
    mock_fs,
    mock_prompt_manager,
):
    png = build_minimal_png(width=4, height=3)
    recorded = ImageAttachment(
        path="artifacts/recorded.png",
        media_type="image/png",
        width=4,
        height=3,
        byte_size=len(png),
        digest="sha256:" + hashlib.sha256(b"recorded").hexdigest(),
    )
    fresh = ImageAttachment(
        path="artifacts/fresh.png",
        media_type="image/png",
        width=4,
        height=3,
        byte_size=len(png),
        digest="sha256:" + hashlib.sha256(b"fresh").hexdigest(),
    )
    content = (
        f"### [recorded.png](/artifacts/recorded.png)\n{image_reference_line(recorded)}\n"
        f"### [fresh.png](/artifacts/fresh.png)\n{image_reference_line(fresh)}"
    )
    mock_context_service.get_context.return_value = ProjectContext(
        header=HEADER, content=content, attachments=[recorded, fresh]
    )
    mock_fs.read_file_bytes.return_value = png
    meta = {
        "cumulative_cost": 0.0,
        "model_override": MODEL,
        "images_unsupported": {MODEL: [recorded.digest]},
    }
    mock_prompt_manager.resolve_message.return_value = "describe them"
    mock_prompt_manager.resolve_agent_metadata.return_value = (
        "developer",
        meta,
        "meta.yaml",
    )
    mock_prompt_manager.fetch_system_prompt.return_value = "system-prompt"
    mock_prompt_manager.log_telemetry.return_value = 0.0

    service.generate_plan(
        user_message="describe them", turn_dir=TURN_DIR, context_files={}
    )

    # Exactly one request: the recorded digest is degraded up front; the fresh
    # image is still carried so a good image is inspected.
    assert len(fake_llm_client.completion_calls) == 1
    parts = fake_llm_client.completion_calls[0]["messages"][1]["content"]
    assert isinstance(parts, list)
    sent_text = parts[0]["text"]
    assert image_unsupported_line(MODEL) in sent_text
    assert image_reference_line(recorded) not in sent_text
    assert image_reference_line(fresh) in sent_text
    assert len([part for part in parts if part.get("type") == "image_url"]) == 1


def test_an_image_rejected_turn_renders_telemetry_once(  # noqa: PLR0913 - one fixture per arranged dependency
    service,
    fake_llm_client,
    mock_context_service,
    mock_fs,
    mock_prompt_manager,
    mock_user_interactor,
):
    meta = {"cumulative_cost": 0.0, "model_override": MODEL}
    _, attachment = _arrange(mock_context_service, mock_fs, mock_prompt_manager, meta)
    cause = RuntimeError("No endpoints found that support image input")
    fake_llm_client.enqueue_error(
        ImageRejectionCandidateError(MODEL, [attachment.digest], cause)
    )

    service.generate_plan(
        user_message="describe it", turn_dir=TURN_DIR, context_files={}
    )

    # Both completions belong to one turn, so its telemetry block announces the
    # turn once: the degraded retry continues the request instead of starting a
    # new one. The `Model:` line is the block's first line and appears in no
    # other message this turn emits, so counting it counts rendered blocks.
    assert len(fake_llm_client.completion_calls) == 2
    telemetry = [
        call.args[0]
        for call in mock_user_interactor.display_message.call_args_list
        if "Model:" in call.args[0]
    ]
    assert len(telemetry) == 1


def test_a_rejection_on_the_retry_is_translated_from_its_own_cause(
    service,
    fake_llm_client,
    mock_context_service,
    mock_fs,
    mock_prompt_manager,
):
    png = build_minimal_png(width=4, height=3)
    first = ImageAttachment(
        path="artifacts/first.png",
        media_type="image/png",
        width=4,
        height=3,
        byte_size=len(png),
        digest="sha256:" + hashlib.sha256(b"first").hexdigest(),
    )
    second = ImageAttachment(
        path="artifacts/second.png",
        media_type="image/png",
        width=4,
        height=3,
        byte_size=len(png),
        digest="sha256:" + hashlib.sha256(b"second").hexdigest(),
    )
    content = (
        f"### [first.png](/artifacts/first.png)\n{image_reference_line(first)}\n"
        f"### [second.png](/artifacts/second.png)\n{image_reference_line(second)}"
    )
    mock_context_service.get_context.return_value = ProjectContext(
        header=HEADER, content=content, attachments=[first, second]
    )
    mock_fs.read_file_bytes.return_value = png
    meta = {"cumulative_cost": 0.0, "model_override": MODEL}
    mock_prompt_manager.resolve_message.return_value = "describe them"
    mock_prompt_manager.resolve_agent_metadata.return_value = (
        "developer",
        meta,
        "meta.yaml",
    )
    mock_prompt_manager.fetch_system_prompt.return_value = "system-prompt"
    mock_prompt_manager.log_telemetry.return_value = 0.0
    first_cause = RuntimeError("first refusal")
    second_cause = RuntimeError("second refusal")
    fake_llm_client.enqueue_error(
        ImageRejectionCandidateError(MODEL, [first.digest], first_cause)
    )
    fake_llm_client.enqueue_error(
        ImageRejectionCandidateError(MODEL, [second.digest], second_cause)
    )

    with pytest.raises(LlmApiError) as excinfo:
        service.generate_plan(
            user_message="describe them", turn_dir=TURN_DIR, context_files={}
        )

    # The retry still sent the second image, so that rejection's own provider
    # cause is the real failure and is translated to a domain error.
    assert str(excinfo.value) == f"LLM Completion failed: {second_cause}"
    assert excinfo.value.__cause__ is second_cause
    assert MODEL not in meta.get("images_unsupported", {})
    assert len(fake_llm_client.completion_calls) == 2


def test_an_image_retry_keeps_the_wait_region_open(  # noqa: PLR0913 - one fixture per arranged dependency
    service,
    fake_llm_client,
    mock_context_service,
    mock_fs,
    mock_prompt_manager,
    mock_user_interactor,
):
    meta = {"cumulative_cost": 0.0, "model_override": MODEL}
    _, attachment = _arrange(mock_context_service, mock_fs, mock_prompt_manager, meta)
    events: list[str] = []
    mock_user_interactor.begin_waiting.side_effect = lambda _message: events.append(
        "begin"
    )
    mock_user_interactor.end_waiting.side_effect = lambda: events.append("end")
    cause = RuntimeError("No endpoints found that support image input")
    fake_llm_client.enqueue_error(
        ImageRejectionCandidateError(MODEL, [attachment.digest], cause)
    )

    service.generate_plan(
        user_message="describe it", turn_dir=TURN_DIR, context_files={}
    )

    # One wait region spans the image attempt and the text-only retry: the
    # retry's begin_waiting relabels the open region instead of erasing and
    # redrawing the spinner, so no end lands between the two begins.
    assert events == ["begin", "begin", "end"]


def test_a_failed_image_retry_closes_the_wait_region(  # noqa: PLR0913 - one fixture per arranged dependency
    service,
    fake_llm_client,
    mock_context_service,
    mock_fs,
    mock_prompt_manager,
    mock_user_interactor,
):
    meta = {"cumulative_cost": 0.0, "model_override": MODEL}
    _, attachment = _arrange(mock_context_service, mock_fs, mock_prompt_manager, meta)
    events: list[str] = []
    mock_user_interactor.begin_waiting.side_effect = lambda _message: events.append(
        "begin"
    )
    mock_user_interactor.end_waiting.side_effect = lambda: events.append("end")
    cause = RuntimeError("No endpoints found that support image input")
    fake_llm_client.enqueue_error(
        ImageRejectionCandidateError(MODEL, [attachment.digest], cause)
    )
    fake_llm_client.enqueue_error(LlmApiError("confirmation still failed"))

    with pytest.raises(LlmApiError):
        service.generate_plan(
            user_message="describe it", turn_dir=TURN_DIR, context_files={}
        )

    # The kept region never leaks: the retry's close and the fallback guard's
    # idempotent close erase it before the error propagates.
    assert events.count("begin") == 2
    assert events[-1] == "end"
