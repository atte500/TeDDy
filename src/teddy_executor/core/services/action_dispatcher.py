import logging
from dataclasses import is_dataclass, asdict
from typing import Protocol, Any, Optional

from teddy_executor.core.domain.models import (
    ActionData,
    ActionLog,
    ActionStatus,
)
from teddy_executor.core.domain.models.shell_output import ShellOutput
from teddy_executor.core.ports.outbound import IFileSystemManager


# --- Protocols for Dependencies ---


class IAction(Protocol):
    """Defines the interface for any action handler."""

    def execute(self, **_kwargs) -> Any: ...


class IActionFactory(Protocol):
    """Defines the interface for the factory that creates actions."""

    def create_action(
        self,
        action_type: str,
        params: Optional[dict] = None,
        session_root: Optional[str] = None,
    ) -> IAction: ...


logger = logging.getLogger(__name__)

# --- Service Implementation ---


class ActionDispatcher:
    """
    A service that dispatches a single action to its handler and logs the result.
    """

    def __init__(
        self,
        action_factory: IActionFactory,
        file_system_manager: IFileSystemManager,
    ):
        self._action_factory = action_factory
        self._file_system_manager = file_system_manager

    def _prepare_execution_params(self, action_data: ActionData) -> dict[str, Any]:
        """Handles parameter validation, translation, and cleaning."""
        params = action_data.params.copy()
        if not isinstance(params, dict):
            if action_data.type == "execute":
                return {"command": params}
            raise TypeError(
                f"Action type '{action_data.type}' requires dictionary parameters, but received type '{type(params).__name__}'."
            )

        param_map = {
            "create_file": {"file_path": "path"},
            "edit": {"file_path": "path"},
            "read": {"source": "path", "resource": "path"},
            "move": {"source": "old_path", "destination": "new_path"},
        }
        type_key = action_data.type.lower()
        if type_key == "create":
            type_key = "create_file"

        mapping = param_map.get(type_key, {})
        for old_key, new_key in mapping.items():
            if old_key in params:
                params[new_key] = params.pop(old_key)

        params.pop("expected_outcome", None)
        params.pop("Description", None)

        # Filter out internal metadata keys (convention: starts with 'metadata_')
        clean_params = {
            k: v for k, v in params.items() if not k.startswith("metadata_")
        }

        return clean_params

    def _execute_and_process_result(
        self,
        action_type: str,
        execution_params: dict[str, Any],
        session_root: Optional[str] = None,
    ) -> tuple[Any, ActionStatus]:
        """Executes the action, normalizes the result, and determines status."""
        if session_root is None:
            action_handler = self._action_factory.create_action(
                action_type, execution_params
            )
        else:
            action_handler = self._action_factory.create_action(
                action_type, execution_params, session_root=session_root
            )
        result = action_handler.execute(**execution_params)

        if is_dataclass(result) and not isinstance(result, type):
            result = asdict(result)

        if isinstance(result, str):
            if action_type.lower() == "read":
                result = {"content": result}
        elif action_type.lower() == "edit" and isinstance(result, list):
            # edit_file now returns a list of scores
            result = {"similarity_scores": result}

        status = ActionStatus.SUCCESS
        if isinstance(result, dict) and "return_code" in result:
            shell_output: ShellOutput = result  # type: ignore
            if shell_output.get("interrupted"):
                # A user interrupt terminated the in-flight command; the
                # (negative) return code produced by the kill must NOT be
                # reported as a plain failure.
                status = ActionStatus.INTERRUPTED
            elif shell_output["return_code"] != 0:
                status = ActionStatus.FAILURE
        return result, status

    def dispatch_and_execute(
        self,
        action_data: ActionData,
        agent_name: Optional[str] = None,
        session_root: Optional[str] = None,
    ) -> ActionLog:
        """
        Takes an ActionData object, finds the corresponding action handler
        via the factory, executes it, and returns the result as an ActionLog.
        """
        action_name = action_data.type.upper()
        log_desc = f" - {action_data.description}" if action_data.description else ""
        is_message_action = action_data.type.upper() == "MESSAGE"
        if not is_message_action:
            logger.info(f"{action_name}{log_desc}")

        log_params = action_data.params.copy()
        if action_data.description and "Description" not in log_params:
            log_params["Description"] = action_data.description

        log_data: dict = {
            "action_type": action_data.type,
            "params": log_params,
            "modified": action_data.modified,
            "modified_fields": action_data.modified_fields,
        }

        try:
            execution_params = self._prepare_execution_params(action_data)
            details, status = self._execute_and_process_result(
                action_data.type, execution_params, session_root=session_root
            )
            log_data["details"] = details
            log_data["status"] = status
            if not is_message_action:
                logger.info(status.value.upper())
        except Exception as e:
            log_data["status"] = ActionStatus.FAILURE
            log_data["details"] = str(e)
            if not is_message_action:
                logger.info("FAILURE")

        return ActionLog(**log_data)
