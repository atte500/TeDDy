"""A local image in the working set renders a reference and rides as an attachment.

Context assembly embeds resources verbatim, so an image path must not reach the
UTF-8 text reader. It renders its one-line reference body and is collected as an
``ImageAttachment`` in render order, and its item figure comes from the image
counter rather than from the empty text it does not have.
"""

from __future__ import annotations

import hashlib

import pytest

from teddy_executor.core.services.context_service import ContextService
from teddy_executor.core.services.web_content_service import WebContentService
from tests.harness.setup.fake_web_content_cache import FakeWebContentCache
from tests.harness.setup.png_fixture import build_minimal_png

IMAGE_PATH = "artifacts/shop-open.png"
SECOND_IMAGE_PATH = "artifacts/cart-closed.png"
MISSING_IMAGE_PATH = "artifacts/gone.png"
SVG_PATH = "diagram.svg"


@pytest.fixture
def service_factory(  # noqa: PLR0913 - mirrors the service's port set
    mock_fs, mock_tree_gen, mock_inspector, mock_llm_client, mock_scraper
):
    def build(config_service=None) -> ContextService:
        return ContextService(
            file_system_manager=mock_fs,
            repo_tree_generator=mock_tree_gen,
            environment_inspector=mock_inspector,
            llm_client=mock_llm_client,
            web_content_service=WebContentService(
                web_scraper=mock_scraper, cache=FakeWebContentCache()
            ),
            config_service=config_service,
        )

    return build


@pytest.fixture
def service(service_factory) -> ContextService:
    return service_factory()


def arrange(mock_fs, mock_tree_gen, mock_inspector, contents=None):
    """Stub the ports that only carry incidental payload furniture."""
    mock_inspector.get_environment_info.return_value = {}
    mock_inspector.get_git_status.return_value = None
    mock_tree_gen.generate_tree.return_value = ""
    mock_fs.is_dir.return_value = False
    mock_fs.resolve_paths_from_files.side_effect = lambda files: files
    mock_fs.read_files_in_vault.return_value = contents or {}


def _sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _rendered_image_paths(content: str, image_paths: list[str]) -> list[str]:
    """Return the image paths in the order their ``### [path]`` headers render.

    The resolver sorts its roster, so expectations are read from the rendered
    content rather than from the input list order, keeping the assertion a
    statement of the render order rather than a re-implementation of the sort.
    """
    return [
        path
        for line in content.splitlines()
        for path in image_paths
        if line.startswith(f"### [{path}]")
    ]


def test_an_image_renders_its_reference_line_and_never_reaches_the_text_reader(
    service, mock_fs, mock_tree_gen, mock_inspector
):
    """The vault reader never sees an image path, so no UTF-8 decode can happen."""
    arrange(mock_fs, mock_tree_gen, mock_inspector)
    png = build_minimal_png(width=4, height=3)
    mock_fs.read_file_bytes.return_value = png

    result = service.get_context(
        context_files={"Resources": [IMAGE_PATH]}, include_tokens=False
    )

    assert "--- IMAGE: image/png" in result.content
    assert "4x3" in result.content
    assert _sha256(png) in result.content
    mock_fs.read_files_in_vault.assert_called_once_with([])
    mock_fs.read_file_bytes.assert_called_once_with(IMAGE_PATH)


def test_images_are_collected_as_attachments_in_render_order(
    service, mock_fs, mock_tree_gen, mock_inspector
):
    arrange(mock_fs, mock_tree_gen, mock_inspector)
    first = build_minimal_png(width=4, height=3)
    second = build_minimal_png(width=8, height=6)
    mock_fs.read_file_bytes.side_effect = lambda path: {
        IMAGE_PATH: first,
        SECOND_IMAGE_PATH: second,
    }[path]

    result = service.get_context(
        context_files={"Resources": [IMAGE_PATH, SECOND_IMAGE_PATH]},
        include_tokens=False,
    )

    collected = {a.path: a for a in result.attachments}
    assert set(collected) == {IMAGE_PATH, SECOND_IMAGE_PATH}
    first_attachment = collected[IMAGE_PATH]
    assert first_attachment.media_type == "image/png"
    assert (first_attachment.width, first_attachment.height) == (4, 3)
    assert first_attachment.byte_size == len(first)
    assert first_attachment.digest == _sha256(first)
    second_attachment = collected[SECOND_IMAGE_PATH]
    assert (second_attachment.width, second_attachment.height) == (8, 6)
    assert [a.path for a in result.attachments] == _rendered_image_paths(
        result.content, [IMAGE_PATH, SECOND_IMAGE_PATH]
    )


def test_a_missing_image_renders_the_image_not_found_marker(
    service, mock_fs, mock_tree_gen, mock_inspector
):
    """A vanished image artifact stays as diagnosable as a missing text file."""
    arrange(mock_fs, mock_tree_gen, mock_inspector)
    mock_fs.read_file_bytes.side_effect = FileNotFoundError(MISSING_IMAGE_PATH)

    result = service.get_context(
        context_files={"Resources": [MISSING_IMAGE_PATH]}, include_tokens=False
    )

    assert "--- IMAGE NOT FOUND ---" in result.content
    assert result.attachments == []


def test_an_svg_stays_on_the_text_path_and_is_not_an_attachment(
    service, mock_fs, mock_tree_gen, mock_inspector
):
    """SVG is XML text; its markup is more informative than a rasterized box."""
    arrange(mock_fs, mock_tree_gen, mock_inspector, {SVG_PATH: "<svg></svg>"})

    result = service.get_context(
        context_files={"Resources": [SVG_PATH]}, include_tokens=False
    )

    assert "<svg></svg>" in result.content
    assert result.attachments == []
    mock_fs.read_file_bytes.assert_not_called()


def test_the_image_item_token_count_comes_from_the_family_estimator(
    service, mock_fs, mock_tree_gen, mock_inspector, mock_llm_client
):
    """The item figure is the provider-family estimate, never a flat charge."""
    arrange(mock_fs, mock_tree_gen, mock_inspector)
    mock_fs.read_file_bytes.return_value = build_minimal_png(width=512, height=512)
    mock_llm_client.get_text_token_count.return_value = 0

    result = service.get_context(
        context_files={"Resources": [IMAGE_PATH]}, model="gpt-4o"
    )

    item = next(item for item in result.items if item.path == IMAGE_PATH)
    assert item.token_count == 255
    mock_llm_client.get_token_count.assert_not_called()
