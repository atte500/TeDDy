# Slice: EDIT on a Directory Crashes Validation
- **Status:** Completed
- **Milestone:** None
- **Depends On:** None
- **Specs:** [Plan Validation](/docs/project/specs/plan-format-validation.md)
- **Prototype:** None
- **Component Docs:** [PlanValidator](/docs/architecture/core/services/plan_validator.md), [LocalFileSystemAdapter](/docs/architecture/adapters/outbound/local_file_system_adapter.md)
- **Scope Slug:** `edit-directory-validation`

## Goal
Make `EditActionValidator.validate` report a validation error instead of raising an uncaught `OSError` when an EDIT targets a directory, so a plan whose EDIT names a directory fails validation cleanly rather than crashing the validation pass.

## Context
- `EditActionValidator.validate` calls `self._file_system_manager.read_raw_file(path_str)` outside the `try` block that converts `PlanValidationError`/`FileNotFoundError` into `ValidationError`.
- Reading a directory raises `OSError: [Errno 21] Is a directory` (`Failed to read raw file at <path>`), which escapes `validate()` and aborts the whole validation pass with a traceback instead of a `ValidationError` naming the offending EDIT.
- The READ validator already guards a directory target, so the EDIT sibling should mirror that guard.

## Scenarios
> As a plan author, I want an EDIT that names a directory to fail validation with a clear message rather than crashing the run.

```gherkin
Given a plan whose EDIT action targets a directory
When validation runs
Then the validator reports a ValidationError naming the EDIT target
And the run does not crash with an uncaught OSError
```

## Edge Cases
- **Directory target**: If the EDIT target is a directory, then validation reports a `ValidationError` rather than raising `OSError`.
- **Missing target**: If the EDIT target does not exist, then validation keeps its existing `FileNotFoundError` → `ValidationError` translation.
- **Regular file**: If the EDIT target is a readable file, then validation proceeds unchanged.

## Key Unknowns
None.

## Impact
1. [EXTEND] `EditActionValidator.validate` — bring the `read_raw_file` call inside the error-translation `try` (or guard the directory target first) so an `OSError` becomes a `ValidationError`.

## Deliverables
- [x] **Fix** - Translate the directory-read `OSError` in `EditActionValidator.validate` into a `ValidationError` naming the EDIT target.
- [x] **Tests** - Cover a directory EDIT target producing a `ValidationError` (not a crash), keeping missing-target and regular-file behavior unchanged.

## Implementation Notes
- Mirrored the READ directory guard in `EditActionValidator.validate`: a directory target raises `PlanValidationError` inside the existing translation block and yields `Path to edit is a directory, not a file: <path>` with an EDIT-specific hint, so the `OSError` never escapes validation.
- Added `test_validate_edit_action_rejects_directory_target` in `tests/suites/unit/core/services/test_validator_edit.py`, asserting the `ValidationError` names the target and that `read_raw_file` is never called.
- Recorded the directory-EDIT postcondition in `docs/architecture/core/services/plan_validator.md`. Full suite green: 3579 passed, 4 skipped.

## Verification
1. Validate a plan with an EDIT whose `File Path` names a directory; confirm a `ValidationError` naming the target rather than a traceback, and confirm the full suite stays green.
