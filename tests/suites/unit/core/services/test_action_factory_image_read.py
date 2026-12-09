"""ActionFactory routes a local raster READ through the image transport.

An accepted raster suffix reads raw bytes, sniffs the media type from the
payload's magic bytes, and returns the one-line reference the contents entry and
request label share — never the file's text. A multi-frame GIF is rejected
asking for a still frame, matching the PDF branch's raise-to-FAILURE precedent.
"""

from __future__ import annotations

import pytest

from teddy_executor.core.domain.models.exceptions import ImageFormatError
from teddy_executor.core.utils.images import (
    build_image_attachment,
    image_reference_line,
    is_animated_gif,
)
from tests.harness.setup.gif_fixture import build_gif
from tests.harness.setup.png_fixture import build_minimal_png


def test_image_read_returns_the_reference_line_and_reads_bytes(factory, mock_fs):
    png = build_minimal_png(width=4, height=3)
    mock_fs.read_file_bytes.return_value = png
    path = "artifacts/shop-open.png"

    action = factory.create_action("READ", {"resource": path, "path": path})
    result = action.execute(path=path)

    assert result == image_reference_line(build_image_attachment(path, png))
    mock_fs.read_file_bytes.assert_called_once_with(path=path)
    mock_fs.read_file.assert_not_called()


def test_media_type_comes_from_magic_bytes_not_the_extension(factory, mock_fs):
    png = build_minimal_png(width=2, height=2)
    mock_fs.read_file_bytes.return_value = png
    mislabelled = "artifacts/shot.jpg"

    action = factory.create_action(
        "READ", {"resource": mislabelled, "path": mislabelled}
    )
    result = action.execute(path=mislabelled)

    assert "image/png" in result
    assert "image/jpeg" not in result


def test_image_read_ignores_a_lines_range(factory, mock_fs):
    png = build_minimal_png()
    mock_fs.read_file_bytes.return_value = png
    path = "artifacts/shot.png"
    params = {"resource": path, "path": path, "lines": "2-5"}

    action = factory.create_action("READ", params)
    result = action.execute(path=path, lines="2-5")

    assert result == image_reference_line(build_image_attachment(path, png))
    mock_fs.read_file_bytes.assert_called_once_with(path=path)


def test_an_animated_gif_is_rejected_asking_for_a_still_frame(factory, mock_fs):
    mock_fs.read_file_bytes.return_value = build_gif(frame_count=3)
    path = "artifacts/spinner.gif"

    action = factory.create_action("READ", {"resource": path, "path": path})
    with pytest.raises(ImageFormatError) as excinfo:
        action.execute(path=path)

    assert "still frame" in str(excinfo.value)


def test_a_still_gif_returns_the_reference_line(factory, mock_fs):
    gif = build_gif(frame_count=1)
    assert is_animated_gif(gif) is False
    mock_fs.read_file_bytes.return_value = gif
    path = "artifacts/badge.gif"

    action = factory.create_action("READ", {"resource": path, "path": path})
    result = action.execute(path=path)

    assert result == image_reference_line(build_image_attachment(path, gif))
