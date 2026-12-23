"""A URL image in the working set renders a reference and rides as an attachment.

Context assembly fetches the URL, receives an image outcome, and must render the
URL's one-line reference while collecting its attachment and raw bytes into the
same maps a local image uses — never the UTF-8 text reader, which an image cannot
survive. The bytes then ride on ``attachment_data`` so request building embeds
them without re-hitting the cache.
"""

from __future__ import annotations

import pytest

from teddy_executor.core.services.context_service import ContextService
from teddy_executor.core.services.web_content_service import WebContentService
from teddy_executor.core.utils.image_tokens import estimate_image_tokens
from tests.harness.setup.fake_web_content_cache import FakeWebContentCache
from tests.harness.setup.fake_web_scraper import FakeWebScraper
from tests.harness.setup.png_fixture import build_minimal_png

URL = "https://example.com/iu/?file=.jpg"


@pytest.fixture
def service_factory(mock_fs, mock_tree_gen, mock_inspector, mock_llm_client):
    def build(scraper) -> ContextService:
        return ContextService(
            file_system_manager=mock_fs,
            repo_tree_generator=mock_tree_gen,
            environment_inspector=mock_inspector,
            llm_client=mock_llm_client,
            web_content_service=WebContentService(
                web_scraper=scraper, cache=FakeWebContentCache()
            ),
        )

    return build


def _arrange(mock_fs, mock_tree_gen, mock_inspector):
    mock_inspector.get_environment_info.return_value = {}
    mock_inspector.get_git_status.return_value = None
    mock_tree_gen.generate_tree.return_value = ""
    mock_fs.is_dir.return_value = False
    mock_fs.resolve_paths_from_files.side_effect = lambda files: files
    mock_fs.read_files_in_vault.return_value = {}


def test_a_url_image_renders_its_reference_and_rides_as_an_attachment(
    service_factory, mock_fs, mock_tree_gen, mock_inspector
):
    _arrange(mock_fs, mock_tree_gen, mock_inspector)
    png = build_minimal_png(width=4, height=3)
    service = service_factory(FakeWebScraper(images={URL: ("image/png", png)}))

    result = service.get_context(
        context_files={"Resources": [URL]}, include_tokens=False
    )

    assert f"### [{URL}]({URL})" in result.content
    assert "--- IMAGE: image/png" in result.content
    assert "4x3" in result.content
    assert [a.path for a in result.attachments] == [URL]
    assert result.attachment_data == {URL: png}
    mock_fs.read_files_in_vault.assert_called_once_with([])


def test_the_url_image_token_count_comes_from_the_image_estimator(
    service_factory, mock_fs, mock_tree_gen, mock_inspector, mock_llm_client
):
    _arrange(mock_fs, mock_tree_gen, mock_inspector)
    png = build_minimal_png()
    service = service_factory(FakeWebScraper(images={URL: ("image/png", png)}))
    mock_llm_client.get_text_token_count.return_value = 0

    result = service.get_context(context_files={"Resources": [URL]})

    item = next(item for item in result.items if item.path == URL)
    assert item.token_count == estimate_image_tokens(None, 2, 2)
    mock_llm_client.get_token_count.assert_not_called()
