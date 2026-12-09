"""ReadActionValidator rejects a known-but-unsupported raster suffix.

READ accepts only PNG, JPEG, WebP, and single-frame GIF. A target naming BMP,
TIFF, HEIC, or AVIF is rejected pre-flight, before transport, naming the
accepted set: the file name alone decides the format, and failing early is
cheaper than failing at the provider. Accepted raster suffixes and non-image
files still pass, so the branch is scoped strictly to the unsupported set.
"""

from __future__ import annotations

import pytest

from teddy_executor.core.domain.models.plan import ActionData
from teddy_executor.core.services.validation_rules.filesystem import (
    ReadActionValidator,
)


def _validate(mock_fs, resource: str):
    mock_fs.path_exists.return_value = True
    mock_fs.is_dir.return_value = False
    validator = ReadActionValidator(mock_fs)
    return validator.validate(ActionData(type="READ", params={"resource": resource}))


@pytest.mark.parametrize("suffix", [".bmp", ".tiff", ".heic", ".avif"])
def test_an_unsupported_raster_suffix_is_rejected_naming_the_accepted_set(
    mock_fs, suffix
):
    errors = _validate(mock_fs, f"artifacts/diagram{suffix}")

    assert len(errors) == 1
    message = errors[0].message
    assert suffix in message
    assert "PNG" in message
    assert "JPEG" in message


@pytest.mark.parametrize("suffix", [".png", ".jpg", ".jpeg", ".webp", ".gif"])
def test_an_accepted_raster_suffix_passes(mock_fs, suffix):
    assert _validate(mock_fs, f"artifacts/shot{suffix}") == []


@pytest.mark.parametrize("resource", ["notes.txt", "archive.zip", "README.md"])
def test_a_non_image_file_is_not_rejected_by_format(mock_fs, resource):
    assert _validate(mock_fs, resource) == []
