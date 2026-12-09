"""Validation contract tests for the Allow Missing tolerance on READ, MOVE, DELETE.

An absent target is tolerated only when the action sets ``allow_missing``; every
other guard (directory, destination-exists, non-empty directory, required
parameter) stays hard so tolerance cannot mask a malformed or scoped action.
"""

from teddy_executor.core.domain.models import ActionData
from teddy_executor.core.services.validation_rules.filesystem import (
    DeleteActionValidator,
    MoveActionValidator,
    ReadActionValidator,
)


def test_read_absent_target_tolerated_when_allowed(mock_fs):
    """
    Given a READ of a path that does not exist, with Allow Missing set,
    When the plan is validated,
    Then no error is produced, so the absence is an expected outcome.
    """
    mock_fs.path_exists.return_value = False
    validator = ReadActionValidator(file_system_manager=mock_fs)

    errors = validator.validate(
        ActionData(
            type="READ",
            params={"resource": "justfile", "allow_missing": True},
        )
    )

    assert errors == []


def test_read_directory_guard_stays_hard_when_allowed(mock_fs):
    """
    Given a READ whose target exists but is a directory, with Allow Missing set,
    When the plan is validated,
    Then the directory guard still fails, because tolerance is about absence only.
    """
    mock_fs.path_exists.return_value = True
    mock_fs.is_dir.return_value = True
    validator = ReadActionValidator(file_system_manager=mock_fs)

    errors = validator.validate(
        ActionData(
            type="READ",
            params={"resource": "some-dir", "allow_missing": True},
        )
    )

    assert len(errors) == 1
    assert "directory" in errors[0].message.lower()


def test_move_absent_source_tolerated_when_allowed(mock_fs):
    """
    Given a MOVE whose source does not exist and no destination, with Allow
    Missing set,
    When the plan is validated,
    Then no error is produced, so the absent source is an expected outcome.
    """
    mock_fs.path_exists.return_value = False
    validator = MoveActionValidator(file_system_manager=mock_fs)

    errors = validator.validate(
        ActionData(
            type="MOVE",
            params={
                "source": "artifacts/shot.png",
                "destination": "artifacts/final.png",
                "allow_missing": True,
            },
        )
    )

    assert errors == []


def test_move_destination_exists_stays_hard_when_allowed(mock_fs):
    """
    Given a MOVE whose destination already exists, with Allow Missing set,
    When the plan is validated,
    Then it still fails on the destination, because only the source tolerates
    absence and MOVE carries no overwrite escape hatch.
    """
    mock_fs.path_exists.side_effect = lambda path: path == "artifacts/final.png"
    validator = MoveActionValidator(file_system_manager=mock_fs)

    errors = validator.validate(
        ActionData(
            type="MOVE",
            params={
                "source": "artifacts/shot.png",
                "destination": "artifacts/final.png",
                "allow_missing": True,
            },
        )
    )

    assert len(errors) == 1
    assert "Destination path already exists" in errors[0].message


def test_move_missing_source_parameter_stays_hard_when_allowed(mock_fs):
    """
    Given a MOVE whose source parameter is empty, with Allow Missing set,
    When the plan is validated,
    Then it still fails as malformed, because tolerance is about absence of a
    target path, not about a missing parameter.
    """
    validator = MoveActionValidator(file_system_manager=mock_fs)

    errors = validator.validate(
        ActionData(
            type="MOVE",
            params={"source": "", "destination": "b.png", "allow_missing": True},
        )
    )

    assert len(errors) == 1
    assert "requires a 'Source' parameter" in errors[0].message


def test_delete_absent_target_tolerated_when_allowed(mock_fs):
    """
    Given a DELETE of a path that does not exist, with Allow Missing set,
    When the plan is validated,
    Then no error is produced, so cleaning an already-clean target is fine.
    """
    mock_fs.path_exists.return_value = False
    validator = DeleteActionValidator(file_system_manager=mock_fs)

    errors = validator.validate(
        ActionData(
            type="DELETE",
            params={"path": "build", "allow_missing": True},
        )
    )

    assert errors == []


def test_delete_non_empty_directory_stays_hard_when_allowed(mock_fs):
    """
    Given a DELETE whose target is a non-empty directory without Recursive, with
    Allow Missing set,
    When the plan is validated,
    Then it still fails on scope, because tolerance is about absence rather than
    about deleting a populated directory.
    """
    mock_fs.path_exists.return_value = True
    mock_fs.is_dir.return_value = True
    mock_fs.list_directory.return_value = ["artifact.bin"]
    validator = DeleteActionValidator(file_system_manager=mock_fs)

    errors = validator.validate(
        ActionData(
            type="DELETE",
            params={"path": "build", "allow_missing": True},
        )
    )

    assert len(errors) == 1
    assert "Directory is not empty" in errors[0].message


def test_delete_missing_path_parameter_stays_hard_when_allowed(mock_fs):
    """
    Given a DELETE whose path parameter is empty, with Allow Missing set,
    When the plan is validated,
    Then it still fails as malformed, because the parameter itself is absent.
    """
    validator = DeleteActionValidator(file_system_manager=mock_fs)

    errors = validator.validate(
        ActionData(type="DELETE", params={"path": "", "allow_missing": True})
    )

    assert len(errors) == 1
    assert "requires a 'Path' parameter" in errors[0].message
