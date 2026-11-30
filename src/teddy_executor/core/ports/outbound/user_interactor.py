from __future__ import annotations
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from teddy_executor.core.domain.models import ActionData, ChangeSet, Plan


class IUserInteractor(ABC):
    @abstractmethod
    def prompt(self, text: str, default: str = "") -> str:
        """
        Prompts the user for input and returns the response.

        Args:
            text: The prompt text to display.
            default: The default value if the user provides no input.

        Returns:
            The user's response as a string.
        """
        pass

    @abstractmethod
    def ask_question(
        self,
        prompt: str,
        resources: list[str] | None = None,
        agent_name: Optional[str] = None,
    ) -> str:
        """
        Asks the user a question and returns their free-text response.

        Args:
            prompt: The question to display to the user.
            resources: Optional list of reference files to display.
            agent_name: Optional name of the agent sending the prompt.

        Returns:
            The user's response as a string.
        """
        pass

    @abstractmethod
    def display_message(self, message: str) -> None:
        """
        Displays an informational message to the user.

        Args:
            message: The message to display.
        """
        pass

    @abstractmethod
    def confirm_plan_review(self, plan: Plan) -> bool:
        """
        Displays a summary of the plan and asks for bulk confirmation.

        Args:
            plan: The Plan to be reviewed.

        Returns:
            True if the plan is approved, False otherwise.
        """
        pass

    @abstractmethod
    def confirm_action(
        self,
        action: ActionData,
        action_prompt: str,
        change_set: Optional[ChangeSet] = None,
    ) -> tuple[bool, str]:
        """
        Displays a prompt describing an action and asks the user for y/n confirmation.
        If the user denies the action, it prompts them for an optional reason.

        Args:
            action: The Action object to be confirmed.
            action_prompt: A non-empty string describing the action to be confirmed.
            change_set: An optional ChangeSet representing the proposed changes for preview.

        Returns:
            A tuple containing:
            - bool: True if the user approved, False otherwise.
            - str: The user's reason for denial, or an empty string.
        """
        ...

    @abstractmethod
    def notify_skipped_action(self, action: ActionData, reason: str) -> None:
        """
        Notifies the user that an action never ran.

        The narration mirrors a dispatched action's header and status lines so a
        skip reads the same whatever stopped it; the reason belongs to the
        execution report rather than to the console line.

        Args:
            action: The Action that was skipped.
            reason: The reason the action was skipped.
        """
        pass

    @abstractmethod
    def confirm_manual_handoff(
        self,
        action_type: str,
        target_agent: str | None,
        resources: list[str],
        message: str,
    ) -> tuple[bool, str]:
        """
        Displays a handoff request and asks for confirmation.
        An empty response means approval. Any text is a rejection reason.

        Returns:
            A tuple of (approved: bool, rejection_reason: str)
        """
        pass

    @abstractmethod
    def notify_warning(self, message: str) -> None:
        """
        Notifies the user of a non-fatal warning (e.g. deprecation).

        Args:
            message: The warning message to display.
        """
        pass

    def begin_waiting(self, message: str) -> None:
        """
        Announces that a blocking wait has begun.

        Display-only. An adapter renders activity for the duration of the wait
        and owns exactly the transient line it draws, so no line printed by
        another caller is ever rewritten. Without an attached terminal the
        operation renders nothing, keeping redirected logs and CI transcripts
        machine-readable.

        This body is deliberately a silent no-op rather than an abstract
        operation: a seam added to a shared contract must stay additive, so an
        adapter written against the older contract remains instantiable. An
        override must never raise, must never read stdin, and must never
        install a process-interrupt handler.

        Args:
            message: A short presentation hint describing the wait. The adapter
                decides whether and how to draw it.
        """
        pass

    def end_waiting(self) -> None:
        """
        Ends the wait announced by ``begin_waiting``.

        Display-only and unbalanced-safe: calling it with no active wait does
        nothing, so a defensive ``finally`` may end a wait a failure already
        ended. An override must erase the region it drew before returning and
        must never raise, so the error that ended the wait propagates onto a
        clean line. The default body renders nothing for the same reason as
        ``begin_waiting``.
        """
        pass
