"""
Validation rules for the 'EDIT' action.
"""

import os
from typing import Optional

from teddy_executor.core.domain.models.plan import (
    ActionData,
    DEFAULT_SIMILARITY_THRESHOLD,
)
from teddy_executor.core.ports.outbound import IConfigService, IFileSystemManager
from teddy_executor.core.services.validation_rules.edit_matcher import (
    AMBIGUITY_HINT,
    find_best_match_and_diff,
    find_best_match_ex,
)
from teddy_executor.core.services.validation_rules.helpers import (
    BaseActionValidator,
    ContextPaths,
    PlanValidationError,
    ValidationError,
    ValidationResult,
    resolve_similarity_threshold,
    validate_path_is_safe,
)
from teddy_executor.core.utils.markdown import embed_in_fence


class EditActionValidator(BaseActionValidator):
    """Validator for the 'EDIT' action."""

    def __init__(
        self, file_system_manager: IFileSystemManager, config_service: IConfigService
    ):
        super().__init__(file_system_manager)
        self._config_service = config_service

    def validate(
        self,
        action: ActionData,
        context_paths: Optional[ContextPaths] = None,
    ) -> ValidationResult:
        """
        Validates an 'edit' action.
        """
        path_str = (
            action.params.get("path")
            or action.params.get("file_path")
            or action.params.get("File Path")
            or action.params.get("path")
        )

        if not isinstance(path_str, str):
            return []

        try:
            validate_path_is_safe(path_str, "EDIT")

            # Context Check: Removed as per 02-04-Context Automation slice.
            # EDIT actions are now allowed on any valid path, relying on the matcher.

            if not self._file_system_manager.path_exists(path_str):
                raise PlanValidationError(
                    f"File to edit does not exist: {path_str}",
                    file_path=path_str,
                )

            if self._file_system_manager.is_dir(path_str):
                raise PlanValidationError(
                    f"Path to edit is a directory, not a file: {path_str}. "
                    "**Hint:** EDIT modifies a file's content, so name the "
                    "file inside the directory instead.",
                    file_path=path_str,
                )

        except (PlanValidationError, FileNotFoundError) as e:
            return [
                ValidationError(
                    message=getattr(e, "message", str(e)),
                    file_path=getattr(e, "file_path", path_str),
                    offending_node=action.node,
                )
            ]

        action_errors: ValidationResult = []
        content = self._file_system_manager.read_raw_file(path_str)

        # Use centralized similarity threshold resolution
        threshold = resolve_similarity_threshold(self._config_service, action.params)

        match_all = action.params.get("match_all", False)
        edits = action.params.get("edits")
        if isinstance(edits, list):
            for edit in edits:
                # Local override from edit metadata takes precedence
                local_match_all = edit.get("match_all", match_all)
                for err in _validate_single_edit(
                    edit, content, path_str, threshold, match_all=local_match_all
                ):
                    # Attach specific FIND CodeBlock node for surgical diagnostics
                    # Fallback to action node if find_node is missing
                    offending_node = edit.get("find_node") or action.node
                    action_errors.append(
                        ValidationError(
                            message=err.message,
                            file_path=err.file_path,
                            offending_node=offending_node,
                        )
                    )
        return action_errors


def _validate_single_edit(
    edit: dict,
    content: str,
    file_path: str,
    threshold: Optional[float] = None,
    match_all: bool = False,
) -> ValidationResult:
    """Validates a single edit dictionary."""
    errors: ValidationResult = []
    find_block = edit.get("find")
    replace_block = edit.get("replace")

    if os.environ.get("TEDDY_DEBUG"):
        print("\n--- TEDDY DEBUG: PlanValidator ---")
        print(f"File: {file_path}")
        print(f"Content (repr): {repr(content)}")
        print(f"Find Block (repr): {repr(find_block)}")
        print("--- END TEDDY DEBUG ---\n")

    if isinstance(find_block, str):
        if find_block == replace_block:
            # Treat identical blocks as a successful no-op (02-04-Context Automation slice)
            return []

        # Use the resilient matcher for all matching logic
        matcher_kwargs = {}
        if threshold is not None:
            matcher_kwargs["threshold"] = threshold

        diff_text, score, is_ambiguous, offset = find_best_match_and_diff(
            content, find_block, **matcher_kwargs
        )

        effective_threshold = (
            threshold if threshold is not None else DEFAULT_SIMILARITY_THRESHOLD
        )
        find_embed = embed_in_fence(find_block, "")

        if is_ambiguous and not match_all and score >= effective_threshold:
            # The ambiguity message reports the decision record facts at four
            # decimals; the not-found path below keeps its rounded score.
            record = find_best_match_ex(content, find_block, **matcher_kwargs)
            errors.append(
                ValidationError(
                    message=(
                        f"The `FIND` block is ambiguous in: {file_path}\n"
                        f"**Similarity Score:** {record.score:.4f}\n"
                        f"**Runner-up Score:** {record.runner_up:.4f}\n"
                        f"**Candidates Above Threshold:** {record.candidate_count}\n"
                        f"**FIND Block:**\n"
                        f"{find_embed}\n"
                        f"**Hint:** {AMBIGUITY_HINT}"
                    ),
                    file_path=str(file_path),
                )
            )
        elif score < effective_threshold:
            error_msg = (
                f"The `FIND` block could not be located in the file: "
                f"{file_path}\n"
                f"**Similarity Score:** {score:.2f}\n"
                f"**Similarity Threshold:** {effective_threshold:.2f}\n"
                f"**FIND Block:**\n"
                f"{find_embed}\n"
            )
            if diff_text:
                # Prepend standard diff headers for high-clarity diagnostics
                # ndiff(find, actual) means '-' is Provided and '+' is Actual
                formatted_diff = f"--- Provided\n+++ Actual\n{diff_text}"
                error_msg += (
                    f"**Closest Match Diff:**\n"
                    f"{embed_in_fence(formatted_diff, 'diff')}\n"
                )

            hint = _get_already_applied_hint(
                content, replace_block, effective_threshold, matcher_kwargs
            )
            error_msg += f"**Hint:** {hint}"
            errors.append(ValidationError(message=error_msg, file_path=str(file_path)))
    return errors


def _get_already_applied_hint(
    content: str,
    replace_block: Optional[str],
    threshold: float,
    matcher_kwargs: dict,
) -> str:
    """Detects if the REPLACE block is already present in the content."""
    replace_score = 0.0
    if isinstance(replace_block, str):
        _, replace_score, _, _ = find_best_match_and_diff(
            content, replace_block, **matcher_kwargs
        )

    if replace_score >= threshold:
        return (
            "The FIND block was not found, but the REPLACE block is already "
            "present. This change might have already been applied."
        )

    return (
        "Review the provided diff and make sure to match the target content "
        "exactly, including whitespace and indentations."
    )


# Removed legacy functional validation rule in favor of EditActionValidator class.
